"""Export the live alertshop database from PostgreSQL into Iceberg tables.

    python -m lake.export init          create the tables and copy everything up to the cutoff
    python -m lake.export incr          copy rows added since the last export
    python -m lake.export incr --replay N
                                        simulate a broken exporter that re-sends the last N orders

Orders, payments and customers are append-only in the shop app, so they are exported
incrementally by id. Products change constantly (stock), so each export replaces the table.
Only rows older than LAG seconds are exported, so a transaction that took an id but has not
committed yet is not skipped over by the id watermark.
"""
import argparse
import time

from lake.common import attach_pg, lake, record

NS = "lake.shop"
LAG = "30 seconds"

DDL = {
    "orders": """CREATE TABLE {ns}.orders (
        id BIGINT, customer_id BIGINT, total DECIMAL(10,2), status VARCHAR, created_at TIMESTAMPTZ
    ) PARTITIONED BY (day(created_at))""",
    "payments": """CREATE TABLE {ns}.payments (
        id BIGINT, order_id BIGINT, status VARCHAR, created_at TIMESTAMPTZ
    ) PARTITIONED BY (day(created_at))""",
    "customers": """CREATE TABLE {ns}.customers (
        id BIGINT, email VARCHAR, created_at TIMESTAMPTZ
    )""",
    "products": """CREATE TABLE {ns}.products (
        id BIGINT, name VARCHAR, price DECIMAL(10,2), stock INTEGER
    )""",
}
APPEND_ONLY = ["orders", "payments", "customers"]

# Lake columns that are renamed copies of a PostgreSQL column (after a RENAME in the lake).
RENAMED = {"orders": {"order_total": "total"}}
# Lake columns that are filled from another table at export time (added later in the lake).
ENRICHED = {"orders": {"payment_status": "p.status"}}


def columns(con, table):
    """(lake column, source expression) for every lake column the exporter can fill."""
    lake_cols = [r[0] for r in con.execute(f"DESCRIBE {NS}.{table}").fetchall()]
    pg_cols = {r[0] for r in con.execute(f"DESCRIBE pg.public.{table}").fetchall()}
    out = []
    for c in lake_cols:
        if c in pg_cols:
            out.append((c, f"o.{c}"))
        elif c in RENAMED.get(table, {}):
            out.append((c, f"o.{RENAMED[table][c]}"))
        elif c in ENRICHED.get(table, {}):
            out.append((c, ENRICHED[table][c]))
    return out


def cutoff(con):
    return con.execute(f"SELECT now() - INTERVAL '{LAG}'").fetchone()[0]


def copy_new(con, table, until, replay=0):
    cols = columns(con, table)
    names = ", ".join(c for c, _ in cols)
    exprs = ", ".join(f"{e} AS {c}" for c, e in cols)
    last, since = con.execute(
        f"SELECT coalesce(max(id), 0), coalesce(max(created_at), '-infinity') FROM {NS}.{table}"
    ).fetchone()
    if replay:
        last -= replay
    join = ""
    if any(e.startswith("p.") for _, e in cols):
        # The shop writes an order and its payment in one transaction. Filtering payments on
        # created_at lets PostgreSQL use its index instead of scanning the whole table.
        join = (f"LEFT JOIN pg.public.payments p ON p.order_id = o.id "
                f"AND p.created_at >= TIMESTAMPTZ '{since}' - INTERVAL '10 minutes'")
    t0 = time.perf_counter()
    n = con.execute(
        f"""INSERT INTO {NS}.{table} ({names})
            SELECT {exprs} FROM pg.public.{table} o {join}
            WHERE o.id > {last} AND o.created_at < '{until}'
            ORDER BY o.created_at"""
    ).fetchone()[0]
    return n, time.perf_counter() - t0


def replace_products(con):
    t0 = time.perf_counter()
    con.execute("BEGIN")
    con.execute(f"DELETE FROM {NS}.products")
    n = con.execute(f"INSERT INTO {NS}.products SELECT id, name, price, stock FROM pg.public.products").fetchone()[0]
    con.execute("COMMIT")
    return n, time.perf_counter() - t0


def init(con):
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {NS}")
    for t, ddl in DDL.items():
        con.execute(f"DROP TABLE IF EXISTS {NS}.{t}")
        con.execute(ddl.format(ns=NS))
    run(con, "init")


def run(con, kind, replay=0):
    until = cutoff(con)
    out = {"kind": kind, "cutoff": until}
    total = time.perf_counter()
    for t in APPEND_ONLY:
        n, s = copy_new(con, t, until, replay if t == "orders" else 0)
        out[t] = {"rows": n, "seconds": round(s, 3)}
    if kind != "replay":
        n, s = replace_products(con)
        out["products"] = {"rows": n, "seconds": round(s, 3)}
    out["seconds"] = round(time.perf_counter() - total, 3)
    print(record("exports", **out))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["init", "incr"])
    ap.add_argument("--replay", type=int, default=0)
    a = ap.parse_args()
    con = lake()
    attach_pg(con)
    if a.action == "init":
        init(con)
    else:
        run(con, "replay" if a.replay else "incr", a.replay)


if __name__ == "__main__":
    main()
