"""Query the orders table as it was at earlier snapshots and times, and check each answer
against PostgreSQL.

    python -m lake.time_travel
"""
import json
import time

import psycopg

from lake.common import RAW, lake, pg_dsn, record


def events():
    path = RAW / "events.jsonl"
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def main():
    con = lake()
    con.execute("SET TimeZone = 'UTC'")
    snaps = con.execute(
        "SELECT sequence_number, snapshot_id, timestamp_ms, operation FROM iceberg_snapshots(lake.shop.orders) "
        "ORDER BY sequence_number").fetchall()
    ev = {e["event"]: e for e in events()}
    picks = [("first export", snaps[0][1])]
    if "add-payment-status" in ev:
        picks.append(("before ADD COLUMN", ev["add-payment-status"]["last_snapshot"]))
    if "rename-total" in ev:
        picks.append(("before RENAME", ev["rename-total"]["last_snapshot"]))
    picks.append(("current", None))

    pg = psycopg.connect(pg_dsn("alertshop"))
    out = []
    for label, sid in picks:
        at = f"AT (VERSION => {sid})" if sid else ""
        t0 = time.perf_counter()
        n, max_id, revenue_col = con.execute(
            f"SELECT count(*), max(id), NULL FROM lake.shop.orders {at}").fetchone()
        secs = time.perf_counter() - t0
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM lake.shop.orders {at}").fetchall()]
        pg_n = pg.execute("SELECT count(*) FROM orders WHERE id <= %s", (max_id,)).fetchone()[0]
        out.append(record("time_travel", label=label, snapshot_id=sid, rows=n, max_id=max_id,
                          postgres_rows_up_to_max_id=pg_n, matches=(n == pg_n),
                          columns=cols, seconds=round(secs, 3)))
        print(out[-1])

    # By timestamp: the table as it was one hour before the last snapshot
    last_ts = snaps[-1][2]
    t0 = time.perf_counter()
    n, max_id = con.execute(
        f"SELECT count(*), max(id) FROM lake.shop.orders AT (TIMESTAMP => TIMESTAMP '{last_ts}' - INTERVAL 1 HOUR)"
    ).fetchone()
    secs = time.perf_counter() - t0
    pg_n = pg.execute("SELECT count(*) FROM orders WHERE id <= %s", (max_id,)).fetchone()[0]
    print(record("time_travel", label="one hour before the last export (by timestamp)", rows=n,
                 max_id=max_id, postgres_rows_up_to_max_id=pg_n, matches=(n == pg_n), seconds=round(secs, 3)))

    # The added column: rows exported before ADD COLUMN read NULL, later rows have a value
    phases = con.execute(
        """SELECT payment_status IS NULL AS was_null, count(*), min(created_at), max(created_at)
           FROM lake.shop.orders GROUP BY 1 ORDER BY 1""").fetchall()
    print(record("time_travel", label="payment_status by export phase",
                 phases=[{"null": p[0], "rows": p[1], "from": p[2], "to": p[3]} for p in phases]))
    print(record("time_travel", label="snapshot count", snapshots=len(snaps),
                 schemas=con.execute("SELECT count(DISTINCT schema_id) FROM iceberg_schemas(lake.shop.orders)").fetchone()[0]))


if __name__ == "__main__":
    main()
