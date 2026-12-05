"""Expire old snapshots, then sweep the files nothing refers to any more.

Keeps the snapshots from the last --keep-hours hours, so time travel still works that far back.

    python -m lake.expire --keep-hours 1
"""
import argparse
import subprocess
import sys
import time

from lake.common import ROOT, garage_bucket, garage_dir_bytes, lake, record

TABLES = ["orders", "payments", "customers", "products"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-hours", type=float, default=1)
    a = ap.parse_args()
    con = lake()
    print(record("expiry", step="before", bucket=garage_bucket(), garage_dir_bytes=garage_dir_bytes()))
    for t in TABLES:
        n0 = con.execute(f"SELECT count(*) FROM iceberg_snapshots(lake.shop.{t})").fetchone()[0]
        t0 = time.perf_counter()
        r = con.execute(
            f"SELECT * FROM iceberg_expire_snapshots('lake.shop.{t}', "
            f"older_than := now() - INTERVAL '{a.keep_hours} hours')").fetchall()[0]
        secs = time.perf_counter() - t0
        print(record("expiry", step="expire", table=t, snapshots_before=n0, deleted=r[0], retained=r[1],
                     seconds=round(secs, 2)))
    print(record("expiry", step="after expire", bucket=garage_bucket(), garage_dir_bytes=garage_dir_bytes()))
    for t in TABLES:
        subprocess.run([sys.executable, "-m", "lake.sweep", f"lake.shop.{t}", "--delete"], cwd=ROOT, check=True)
    print(record("expiry", step="after sweep", bucket=garage_bucket(), garage_dir_bytes=garage_dir_bytes()))


if __name__ == "__main__":
    main()
