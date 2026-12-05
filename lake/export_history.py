"""One-off export of the older shop database (two years, 22 million orders) into lake.history.

    python -m lake.export_history
"""
import time

from lake.common import attach_pg, lake, record


def main():
    con = lake()
    attach_pg(con, "shop")
    con.execute("CREATE SCHEMA IF NOT EXISTS lake.history")
    con.execute("DROP TABLE IF EXISTS lake.history.orders")
    con.execute("DROP TABLE IF EXISTS lake.history.customers")
    con.execute("""CREATE TABLE lake.history.orders (
        id BIGINT, customer_id INTEGER, status VARCHAR, total DECIMAL(10,2), created_at TIMESTAMPTZ
    ) PARTITIONED BY (month(created_at))""")
    con.execute("""CREATE TABLE lake.history.customers (
        id INTEGER, email VARCHAR, full_name VARCHAR, country VARCHAR, created_at TIMESTAMPTZ
    )""")
    out = {}
    for t, cols in [("customers", "id, email, full_name, country, created_at"),
                    ("orders", "id, customer_id, status, total, created_at")]:
        t0 = time.perf_counter()
        n = con.execute(
            f"INSERT INTO lake.history.{t} SELECT {cols} FROM pg.public.{t} ORDER BY created_at"
        ).fetchone()[0]
        secs = time.perf_counter() - t0
        files, size = con.execute(
            f"SELECT count(*), sum(file_size_in_bytes) FROM iceberg_files(lake.history.{t})"
        ).fetchone()
        out[t] = {"rows": n, "seconds": round(secs, 2), "files": files, "bytes": size}
    print(record("history_export", **out))


if __name__ == "__main__":
    main()
