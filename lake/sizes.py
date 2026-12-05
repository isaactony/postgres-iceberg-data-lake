"""Storage on both sides: PostgreSQL tables and indexes, and the Iceberg tables in Garage.

    python -m lake.sizes --label after-init
"""
import argparse

import psycopg

from lake.common import garage_bucket, garage_dir_bytes, lake, pg_dsn, record

TABLES = ["orders", "payments", "customers", "products"]


def pg_sizes(db="alertshop"):
    with psycopg.connect(pg_dsn(db)) as c:
        rows = c.execute(
            """SELECT relname, pg_table_size(oid), pg_indexes_size(oid), reltuples::bigint
               FROM pg_class WHERE relname = ANY(%s) AND relkind = 'r'""",
            (TABLES,),
        ).fetchall()
    return {r[0]: {"table_bytes": r[1], "index_bytes": r[2], "est_rows": r[3]} for r in rows}


def lake_sizes(con):
    out = {}
    for t in TABLES:
        files = con.execute(
            f"""SELECT count(*) FILTER (WHERE content = 0),
                       count(*) FILTER (WHERE content <> 0),
                       coalesce(sum(file_size_in_bytes) FILTER (WHERE content = 0), 0),
                       coalesce(sum(record_count) FILTER (WHERE content = 0), 0)
                FROM iceberg_files(lake.shop.{t})"""
        ).fetchone()
        snaps = con.execute(f"SELECT count(*) FROM iceberg_snapshots(lake.shop.{t})").fetchone()[0]
        out[t] = {
            "data_files": files[0],
            "delete_files": files[1],
            "data_bytes": files[2],
            "records_in_files": files[3],
            "snapshots": snaps,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    a = ap.parse_args()
    con = lake()
    print(record("sizes", label=a.label, postgres=pg_sizes(), lake=lake_sizes(con), garage_dir_bytes=garage_dir_bytes(), garage_bucket=garage_bucket()))


if __name__ == "__main__":
    main()
