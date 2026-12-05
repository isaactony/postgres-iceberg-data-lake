"""Measure what an export costs the live database.

Runs primary-key lookups on alertshop.orders, ten per second, and the shop's own
"orders in the last five minutes" query once a second, and records each latency.
Run it alone for a baseline, then again while an export is running.

    python -m lake.probe --seconds 120 --label idle
    python -m lake.probe --label init --while-pid <exporter pid>
"""
import argparse
import os
import random
import statistics
import time

import psycopg

from lake.common import pg_dsn, record


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--label", required=True)
    ap.add_argument("--while-pid", type=int, help="stop when this process exits instead of after --seconds")
    a = ap.parse_args()

    conn = psycopg.connect(pg_dsn("alertshop"), autocommit=True)
    cur = conn.cursor()
    cur.execute("SELECT max(id) FROM orders")
    top = cur.fetchone()[0]
    point, recent = [], []
    end = time.time() + a.seconds
    tick = 0
    started = time.time()

    def running():
        if a.while_pid:
            return os.path.exists(f"/proc/{a.while_pid}")
        return time.time() < end

    while running():
        loop = t0 = time.perf_counter()
        cur.execute("SELECT total, status FROM orders WHERE id = %s", (random.randint(1, top),))
        cur.fetchall()
        point.append((time.perf_counter() - t0) * 1000)
        if tick % 10 == 0:
            t0 = time.perf_counter()
            cur.execute("SELECT count(*), sum(total) FROM orders WHERE created_at > now() - interval '5 minutes'")
            cur.fetchall()
            recent.append((time.perf_counter() - t0) * 1000)
        tick += 1
        time.sleep(max(0, 0.1 - (time.perf_counter() - loop)))

    out = record(
        "probe",
        label=a.label,
        seconds=round(time.time() - started, 1),
        point_n=len(point),
        point_p50_ms=round(statistics.median(point), 3),
        point_p99_ms=round(pct(point, 0.99), 3),
        point_max_ms=round(max(point), 3),
        recent_n=len(recent),
        recent_p50_ms=round(statistics.median(recent), 3),
        recent_p99_ms=round(pct(recent, 0.99), 3),
    )
    print(out)


if __name__ == "__main__":
    main()
