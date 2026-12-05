"""Run the reporting queries on PostgreSQL and on the lake, cold and warm, and check the answers.

    python -m lake.compare --dataset live --label compacted
    python -m lake.compare --dataset live --label small-files --only lake

Cold run, PostgreSQL: the database's pages are evicted from shared_buffers with
pg_buffercache_evict() and the OS page cache is dropped. The server is not restarted,
because the shop app is writing to it.
Cold run, lake: the OS page cache is dropped (Garage reads from disk) and the query runs
in a fresh DuckDB process with nothing cached.
Five warm runs follow in the same session and the median is reported.
"""
import argparse
import datetime as dt
import decimal
import json
import resource
import statistics
import subprocess
import sys
import time

import psycopg

from lake.common import RAW, ROOT, lake, pg_dsn, record
from lake.queries import DATASETS, QUERIES, sql_for

WARM = 5


def norm(v):
    if isinstance(v, (float, decimal.Decimal)):
        return round(float(v), 2)
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).isoformat()
    return v


def norm_rows(rows):
    return [[norm(v) for v in r] for r in rows]


def drop_os_cache():
    subprocess.run(["sync"], check=True)
    with open("/proc/sys/vm/drop_caches", "w") as f:
        f.write("3\n")


def evict_pg(db):
    sql = (
        "CREATE EXTENSION IF NOT EXISTS pg_buffercache; "
        "SELECT count(*) FILTER (WHERE e) FROM ("
        " SELECT pg_buffercache_evict(bufferid) IS NOT NULL AS e FROM pg_buffercache"
        f" WHERE reldatabase = (SELECT oid FROM pg_database WHERE datname = '{db}')) s;"
    )
    subprocess.run(["sudo", "-u", "postgres", "psql", "-d", "postgres", "-qAtc", sql],
                   check=True, capture_output=True)


def run_pg(dataset, qid):
    db = DATASETS[dataset]["pg_db"]
    sql = sql_for(dataset, "pg", qid)
    evict_pg(db)
    drop_os_cache()
    times = []
    with psycopg.connect(pg_dsn(db), autocommit=True) as c:
        c.execute("SET TimeZone = 'UTC'")
        for _ in range(1 + WARM):
            t0 = time.perf_counter()
            rows = c.execute(sql).fetchall()
            times.append(time.perf_counter() - t0)
    return times, norm_rows(rows), None


def lake_child(dataset, qid):
    """Runs inside a fresh process: one cold run, then the warm runs."""
    sql = sql_for(dataset, "lake", qid)
    con = lake()
    con.execute("SET TimeZone = 'UTC'")
    times = []
    for _ in range(1 + WARM):
        t0 = time.perf_counter()
        rows = con.execute(sql).fetchall()
        times.append(time.perf_counter() - t0)
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(json.dumps({"times": times, "rows": norm_rows(rows), "rss_mb": rss_mb}, default=str))


def run_lake(dataset, qid):
    drop_os_cache()
    out = subprocess.run(
        [sys.executable, "-m", "lake.compare", "--child", dataset, qid],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    d = json.loads(out.strip().splitlines()[-1])
    return d["times"], d["rows"], d["rss_mb"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", choices=list(DATASETS))
    ap.add_argument("--label", default="")
    ap.add_argument("--only", choices=["postgres", "lake"])
    ap.add_argument("--query")
    ap.add_argument("--child", nargs=2)
    a = ap.parse_args()
    if a.child:
        lake_child(*a.child)
        return

    engines = [a.only] if a.only else ["postgres", "lake"]
    answers = {}
    for qid, title, _ in QUERIES:
        if a.query and qid != a.query:
            continue
        if sql_for(a.dataset, "pg", qid) is None:
            continue
        for eng in engines:
            times, rows, rss = (run_pg if eng == "postgres" else run_lake)(a.dataset, qid)
            answers[(qid, eng)] = rows
            r = record("queries", dataset=a.dataset, label=a.label, engine=eng, query=qid,
                       cold=round(times[0], 4), warm=[round(t, 4) for t in times[1:]],
                       warm_median=round(statistics.median(times[1:]), 4), rss_mb=rss)
            print(f"{a.dataset:8} {eng:8} {qid:28} cold {r['cold']:8.3f}s  warm {r['warm_median']:8.3f}s")
            with open(RAW / f"answers_{a.dataset}_{eng}_{a.label or 'run'}.json", "a") as f:
                f.write(json.dumps({"query": qid, "rows": rows}) + "\n")
        if len(engines) == 2:
            same = answers[(qid, "postgres")] == answers[(qid, "lake")]
            print(f"{'':8} {'check':8} {qid:28} {'same answer' if same else 'DIFFERENT'}")
            record("checks", dataset=a.dataset, label=a.label, query=qid, same=same)


if __name__ == "__main__":
    main()
