"""Schema changes on the lake tables, recorded with the snapshot they happened after.

    python -m lake.schema_change add-payment-status
    python -m lake.schema_change rename-total
"""
import sys
import time

from lake.common import lake, record

CHANGES = {
    "add-payment-status": "ALTER TABLE lake.shop.orders ADD COLUMN payment_status VARCHAR",
    "rename-total": "ALTER TABLE lake.shop.orders RENAME COLUMN total TO order_total",
}


def main():
    name = sys.argv[1]
    con = lake()
    before = con.execute(
        "SELECT snapshot_id FROM iceberg_refs(lake.shop.orders) WHERE name = 'main'"
    ).fetchall()[0][0]
    files_before = con.execute("SELECT count(*) FROM iceberg_files(lake.shop.orders)").fetchone()[0]
    t0 = time.perf_counter()
    con.execute(CHANGES[name])
    secs = time.perf_counter() - t0
    files_after = con.execute("SELECT count(*) FROM iceberg_files(lake.shop.orders)").fetchone()[0]
    schemas = con.execute("SELECT count(DISTINCT schema_id) FROM iceberg_schemas(lake.shop.orders)").fetchone()[0]
    print(record("events", event=name, sql=CHANGES[name], seconds=round(secs, 3), last_snapshot=before,
                 files_before=files_before, files_after=files_after, schema_versions=schemas))


if __name__ == "__main__":
    main()
