"""A broken export, how it shows up, and the rollback.

The exporter is run with --replay 5000, as if its watermark had been read wrong, so the last
5,000 orders are written a second time. A reconciliation against PostgreSQL catches it and
iceberg_rollback_to_snapshot puts the table back.

    python -m lake.rollback_demo
"""
import subprocess
import sys
import time

import psycopg

from lake.common import ROOT, lake, pg_dsn, record


def state(con, pg):
    sid = con.execute("SELECT snapshot_id FROM iceberg_refs(lake.shop.orders) WHERE name = 'main'").fetchall()[0][0]
    n, distinct, max_id = con.execute(
        "SELECT count(*), count(DISTINCT id), max(id) FROM lake.shop.orders").fetchone()
    pg_n = pg.execute("SELECT count(*) FROM orders WHERE id <= %s", (max_id,)).fetchone()[0]
    return {"snapshot_id": sid, "rows": n, "distinct_ids": distinct, "duplicates": n - distinct,
            "postgres_rows_up_to_max_id": pg_n, "reconciles": n == pg_n}


def main():
    pg = psycopg.connect(pg_dsn("alertshop"))
    con = lake()
    before = state(con, pg)
    print(record("rollback", step="before", **before))

    subprocess.run([sys.executable, "-m", "lake.export", "incr", "--replay", "5000"], cwd=ROOT, check=True)

    con = lake()
    bad = state(con, pg)
    print(record("rollback", step="after bad export", **bad))

    t0 = time.perf_counter()
    con.execute(f"SELECT * FROM iceberg_rollback_to_snapshot('lake.shop.orders', {before['snapshot_id']})").fetchall()
    secs = time.perf_counter() - t0
    con = lake()
    print(record("rollback", step="after rollback", seconds=round(secs, 3), **state(con, pg)))

    subprocess.run([sys.executable, "-m", "lake.export", "incr"], cwd=ROOT, check=True)
    con = lake()
    print(record("rollback", step="after next normal export", **state(con, pg)))


if __name__ == "__main__":
    main()
