"""Connections to the lake (DuckDB + Lakekeeper + Garage) and to PostgreSQL."""
import json
import os
import subprocess
import time
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "results" / "raw"
CATALOG = "http://127.0.0.1:8181/catalog"
WAREHOUSE = "shop"


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k, v)


load_env()


def lake(threads=4, memory="2GB"):
    """DuckDB connection with the Iceberg catalog attached as `lake`."""
    con = duckdb.connect()
    con.execute(f"SET threads={threads}; SET memory_limit='{memory}'")
    # Iceberg snapshot times are UTC. In a non-UTC session iceberg_expire_snapshots shifts the
    # older_than cutoff by the UTC offset (it removed 5 of 6 snapshots instead of 3 in a test),
    # so every lake session runs in UTC.
    con.execute("SET TimeZone = 'UTC'")
    con.execute("LOAD iceberg; LOAD httpfs; LOAD postgres")
    con.execute(
        "CREATE SECRET garage (TYPE s3, KEY_ID ?, SECRET ?, ENDPOINT '127.0.0.1:3900', "
        "URL_STYLE 'path', USE_SSL false, REGION 'garage')",
        [os.environ["S3_KEY_ID"], os.environ["S3_SECRET"]],
    )
    con.execute(
        f"ATTACH '{WAREHOUSE}' AS lake (TYPE iceberg, ENDPOINT '{CATALOG}', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')"
    )
    return con


def attach_pg(con, db="alertshop"):
    """Attach the live shop database read-only as `pg`."""
    con.execute(
        f"ATTACH '{pg_dsn(db)}' AS pg (TYPE postgres, READ_ONLY)"
    )


def pg_dsn(db="alertshop"):
    return f"dbname={db} host=127.0.0.1 user=lake_reader password={os.environ['LAKE_READER_PW']}"


def record(name, **fields):
    """Append one measurement to results/raw/<name>.jsonl."""
    RAW.mkdir(parents=True, exist_ok=True)
    fields.setdefault("at", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    with open(RAW / f"{name}.jsonl", "a") as f:
        f.write(json.dumps(fields, default=str) + "\n")
    return fields


def bucket_usage(prefix="warehouse/"):
    """Objects and bytes under a prefix in the lake bucket, from Garage's S3 API via DuckDB."""
    con = duckdb.connect()
    con.execute("LOAD httpfs")
    con.execute(
        "CREATE SECRET g (TYPE s3, KEY_ID ?, SECRET ?, ENDPOINT '127.0.0.1:3900', "
        "URL_STYLE 'path', USE_SSL false, REGION 'garage')",
        [os.environ["S3_KEY_ID"], os.environ["S3_SECRET"]],
    )
    return con


def garage_bucket():
    """Objects and logical bytes in the lake bucket, as Garage reports them."""
    out = subprocess.run(["garage", "-c", "/etc/garage/garage.toml", "bucket", "info", "lake"],
                         capture_output=True, text=True).stdout
    objects = size = None
    for line in out.splitlines():
        if line.startswith("Objects:"):
            objects = int(line.split()[1])
        if line.startswith("Size:"):
            size = line.split(":", 1)[1].strip()
    return {"objects": objects, "size": size}


def garage_dir_bytes():
    out = subprocess.run(["du", "-sb", "/var/lib/garage"], capture_output=True, text=True).stdout
    return int(out.split()[0])
