"""Delete data files that no snapshot of a table refers to any more.

DuckDB's iceberg_expire_snapshots (and PyIceberg's) only remove snapshots from the table
metadata. The Parquet files those snapshots pointed at stay in the bucket until something
deletes them, which is the job Spark's remove_orphan_files does. This is that job for the
data/ folder of one table: list the objects, keep every file referenced by any remaining
snapshot, and delete the rest if they are older than --min-age-minutes (so a file written by
an export that has not committed yet is never touched).

    python -m lake.sweep lake.shop.orders            dry run
    python -m lake.sweep lake.shop.orders --delete
"""
import argparse
import datetime as dt
import os

from pyarrow import fs

from lake.common import lake, record


def s3():
    return fs.S3FileSystem(
        access_key=os.environ["S3_KEY_ID"], secret_key=os.environ["S3_SECRET"],
        endpoint_override="http://127.0.0.1:3900", region="garage", scheme="http",
    )


def referenced(con, table):
    """Every data and delete file referenced by any snapshot still in the metadata."""
    snaps = [r[0] for r in con.execute(f"SELECT snapshot_id FROM iceberg_snapshots({table})").fetchall()]
    keep = set()
    for sid in snaps:
        rows = con.execute(
            f"SELECT file_path FROM iceberg_files({table}, snapshot_from_id := {sid})"
        ).fetchall()
        keep.update(r[0] for r in rows)
    return keep, len(snaps)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("table")
    ap.add_argument("--delete", action="store_true")
    ap.add_argument("--min-age-minutes", type=int, default=15)
    a = ap.parse_args()

    con = lake()
    keep, nsnaps = referenced(con, a.table)
    if not keep:
        raise SystemExit("no referenced files found, refusing to sweep")
    prefixes = {p.split("/data/", 1)[0] + "/data" for p in keep}
    if len(prefixes) != 1 or any("/data/" not in p for p in keep):
        raise SystemExit(f"unexpected file layout: {prefixes}")
    prefix = next(iter(prefixes)).removeprefix("s3://")

    s = s3()
    infos = s.get_file_info(fs.FileSelector(prefix, recursive=True))
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=a.min_age_minutes)
    orphans = [i for i in infos if i.is_file and f"s3://{i.path}" not in keep and i.mtime < cutoff]
    total = sum(i.size for i in infos if i.is_file)
    freed = sum(i.size for i in orphans)
    if a.delete:
        for i in orphans:
            s.delete_file(i.path)
    print(record("sweep", table=a.table, snapshots=nsnaps, referenced=len(keep),
                 objects=sum(1 for i in infos if i.is_file), bytes=total,
                 orphans=len(orphans), orphan_bytes=freed, deleted=a.delete))


if __name__ == "__main__":
    main()
