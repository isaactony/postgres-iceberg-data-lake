# A Small Data Lake With Parquet and Iceberg on One VPS

A live PostgreSQL shop database exported into Apache Iceberg tables on one 4-core server, stored as Parquet in a self-hosted S3 store and queried with DuckDB. The lab runs the exports while the shop keeps taking orders, then exercises time travel, a rollback, schema changes, compaction and snapshot expiry, and compares speed, storage and cost with keeping everything in PostgreSQL.

![PostgreSQL and the lake on two years of orders](images/queries-history.png)

## The stack

| Part | What it does | Version | Memory at rest |
|---|---|---|---|
| PostgreSQL | the shop's database, and the lake catalog's database | 17.12 | already running |
| Garage | S3-compatible object store for the Parquet and metadata files | 2.6.0 | 20 MB |
| Lakekeeper | Iceberg REST catalog, keeps its state in PostgreSQL | 0.15.1 | 31 MB |
| DuckDB | exports, maintenance and queries, through its `iceberg` and `postgres` extensions | 2.0.1 | per process |

Garage stands in for MinIO, whose open-source server was archived in 2025 and is no longer distributed as binaries. Both services listen on localhost only, and the S3 key and database passwords live in `/root/lake/.env`, which is not in the repository.

## The data

`alertshop` is the database of a small shop app that writes about ten orders a second, each with a payment row and stock updates, so the exports run against a database that is really changing. At the start it held 5.57 million orders and payments covering one week. `shop` is an older, static database with 22.2 million orders over two years, exported once as `lake.history` to have a larger table to compare.

| Lake table | Source | Partitioned by | Export |
|---|---|---|---|
| `shop.orders` | `alertshop.orders` | day of `created_at` | incremental by id |
| `shop.payments` | `alertshop.payments` | day of `created_at` | incremental by id |
| `shop.customers` | `alertshop.customers` | none | incremental by id |
| `shop.products` | `alertshop.products` | none | replaced every export (stock changes constantly) |
| `history.orders` | `shop.orders` | month of `created_at` | once |
| `history.customers` | `shop.customers` | none | once |

The exporter only takes rows older than 30 seconds, so a transaction that has taken an id but not yet committed is never skipped by the id watermark. It reads PostgreSQL through a read-only role, `lake_reader`.

## Results

**First export**

| | PostgreSQL (table + indexes) | Iceberg Parquet | Export time |
|---|---|---|---|
| Live orders, 5.57M rows | 688 MB (307 MB indexes) | 98 MB in 8 files | 11.2 s |
| Live payments, 5.57M rows | 631 MB (250 MB indexes) | 77 MB in 8 files | 12.0 s |
| History orders, 22.2M rows | 2.69 GB (1.20 GB indexes) | 399 MB in 25 files | 39.1 s |

A probe ran primary-key lookups on the live database ten times a second during the first export. The median was 1.70 ms during the export and 1.91 ms idle, and the 99th percentile 6.5 ms against 8.9 ms, so the export did not measurably slow the shop.

**Incremental exports**

65 exports followed while the shop kept writing, the first 24 two minutes apart and the rest 30 seconds apart. After export 30 the lake's orders table gained a `payment_status` column, filled from payments from then on. After export 60 its `total` column was renamed `order_total`. PostgreSQL's schema was not touched.

![Export time per batch](images/export-batches.png)

Appending new orders stayed around 0.1 s. Replacing the products table went from 0.06 s to 3.5 s, because DuckDB's `DELETE` writes a position-delete file rather than dropping the old data file, so every export left one more data file and one more delete file to read. The whole export went from 1.1 s to 7.1 s.

**Schema changes**

| Change | Time | Data files rewritten |
|---|---|---|
| `ADD COLUMN payment_status VARCHAR` | 0.10 s | 0 of 38 |
| `RENAME COLUMN total TO order_total` | 0.07 s | 0 of 68 |

The 5,603,217 orders exported before the new column read it as NULL, and the 13,102 exported after it have a value. Reading an old snapshot returns the columns as they were then, so the first export still shows `total` and no `payment_status`.

**Time travel**

| Version read | Rows | Matches PostgreSQL |
|---|---|---|
| First export | 5,572,123 | yes |
| Snapshot before ADD COLUMN | 5,603,217 | yes |
| Snapshot before RENAME | 5,614,359 | yes |
| One hour before the last export (by timestamp) | 5,579,613 | yes |
| Current | 5,616,319 | yes |

"Matches" means the row count equals PostgreSQL's count of orders up to the highest id in that version. Each read took 0.1 to 0.6 s.

**A broken export and the rollback**

The exporter was run as if its watermark had been read 5,000 ids too low.

| Step | Rows | Duplicates | Reconciles with PostgreSQL |
|---|---|---|---|
| Before | 5,616,319 | 0 | yes |
| After the bad export | 5,621,624 | 5,000 | no |
| After `iceberg_rollback_to_snapshot` (0.11 s) | 5,616,319 | 0 | yes |
| After the next normal export | 5,616,730 | 0 | yes |

The rollback also removed 305 legitimate new orders the bad export had written, and the next export picked them up again because its watermark comes from the table itself.

**Compaction**

| Table | Files before | Files after | Time |
|---|---|---|---|
| orders | 74 | 8 | 1.8 s |
| payments | 75 | 8 | not timed |
| products | 67 data + 66 delete files, 7.1 MB | 1 file, 85 KB | 2.1 s |

![Cold query time before and after compaction](images/small-files-cold.png)

Cold queries, in a fresh DuckDB process with the OS cache dropped, got roughly twice as fast. Warm runs barely changed (the largest gain was 0.72 s to 0.48 s on the orders-to-payments join), because by then the metadata is already read.

**Expiry and the orphan sweep**

`iceberg_expire_snapshots` removes snapshots from the table metadata but does not delete any files, in DuckDB and in PyIceberg. `lake/sweep.py` lists each table's data folder, keeps every file a remaining snapshot refers to, and deletes the rest if they are more than 15 minutes old. After compaction and expiry it deleted 269 files (16.4 MB), which was 68 small files each from orders and payments and 133 from products. Garage queued the blocks for garbage collection rather than freeing the disk at once, and the data directory had not shrunk 40 minutes later. The metadata folders (manifests, manifest lists and old `metadata.json` files, about 1,100 objects and under 5 MB) are not swept.

**PostgreSQL against the lake**

Every query is bounded by a fixed cutoff so both sides answer over exactly the same rows, and every answer matched (9 of 9 on the live data in each run, 8 of 8 on the history).

Two years of orders, 22.2M rows (warm median of five, seconds)

| Query | PostgreSQL | DuckDB on Iceberg |
|---|---|---|
| Revenue per day | 21.8 | 1.78 |
| Orders per hour, last 24 hours | 1.43 | 0.19 |
| Average order by hour of day | 11.6 | 0.84 |
| Order status mix per day | 31.7 | 1.61 |
| Distinct customers per day | 37.4 | 2.12 |
| Top 10 customers (join) | 20.3 | 6.87 |
| One customer's orders | 0.002 | 0.136 |
| One hour's orders | 1.19 | 0.068 |

The live week, 5.6M rows, compacted lake (warm median of five, seconds)

| Query | PostgreSQL | DuckDB on Iceberg |
|---|---|---|
| Revenue per day | 3.83 | 0.51 |
| Orders per hour, last 24 hours | 0.82 | 0.17 |
| Average order by hour of day | 5.08 | 0.30 |
| Order status mix per day | 3.65 | 0.45 |
| Distinct customers per day | 9.90 | 0.61 |
| Top 10 customers (join) | 7.61 | 1.09 |
| Orders with no payment (join) | 2.94 | 0.48 |
| One customer's orders | 0.002 | 0.072 |
| One hour's orders | 0.015 | 0.028 |

![PostgreSQL and the lake on the live week](images/queries-live.png)

PostgreSQL wins the queries an index answers. The live `orders` table has indexes on `customer_id` and `created_at`, so it wins both lookups there. The history table has no index on `created_at`, so the one-hour query scans it. Cold runs and every individual run are in `results/raw/queries.jsonl`. The DuckDB process peaked at 154 to 873 MB on the live queries and 2.0 GB on the history join.

**Storage and cost**

![Storage on disk](images/storage.png)

| | PostgreSQL | Lake |
|---|---|---|
| Live tables (orders, payments, customers, products) | 1.36 GB with indexes | 178 MB |
| Two years of history (orders, customers) | 2.91 GB with indexes | 413 MB |
| Extra services | none | Garage and Lakekeeper, about 50 MB of memory |

At this size the storage bill is negligible either way. Object storage list prices at the time of writing were about €2.49 per 250 GB a month at Contabo, €6.49 for 1 TB at Hetzner and $6.95 per TB at Backblaze B2, and AWS lists S3 Standard at $0.023 per GB-month against $0.08 for gp3 block storage. Check current prices before relying on them.

## Environment

Contabo VPS, 4 vCPU AMD EPYC, 8 GB RAM, no swap, Ubuntu 24.04. PostgreSQL 17.12 with `shared_buffers` 2GB and its default parallel settings, DuckDB 2.0.1 with 4 threads and a 2 GB memory limit, Garage 2.6.0, Lakekeeper 0.15.1, PyIceberg 0.12.0 (used only to check what its expiry does). The same server also runs the shop app, Grafana, Prometheus and MySQL.

## Repository layout

```
scripts/install-garage.sh       Garage as a systemd service, the lake bucket and its key
scripts/install-lakekeeper.sh   Lakekeeper, its PostgreSQL database, and the "shop" warehouse on Garage
scripts/create-reader.sh        the read-only lake_reader role
scripts/initial-export.sh       the first export with the live-database probe alongside
scripts/incremental.sh          65 incremental exports with the two schema changes
scripts/after-incremental.sh    time travel, rollback, compaction, the query comparison, expiry
scripts/charts.py               the charts in images/
lake/common.py                  DuckDB with the catalog attached, the PostgreSQL DSN, result logging
lake/export.py                  the exporter (init, incr, --replay)
lake/export_history.py          the one-off history export
lake/probe.py                   latency probe on the live database
lake/schema_change.py           ADD COLUMN and RENAME on the lake table
lake/time_travel.py             reads by snapshot and timestamp, checked against PostgreSQL
lake/rollback_demo.py           the broken export, detection and rollback
lake/compact.py                 iceberg_rewrite_data_files on each table
lake/expire.py                  snapshot expiry followed by the sweep
lake/sweep.py                   deletes data files no snapshot refers to
lake/queries.py                 the reporting queries for both sides
lake/compare.py                 cold and warm runs and the answer check
lake/sizes.py                   storage on both sides
results/raw/                    every measurement as JSON lines, and each side's answers
```

## Reproduce it

The scripts expect the repository at `/root/lake`, a running PostgreSQL 17 with the `alertshop` and `shop` databases, and Python 3.12.

```bash
sudo bash scripts/install-garage.sh
sudo bash scripts/install-lakekeeper.sh
sudo bash scripts/create-reader.sh
python3 -m venv .venv && .venv/bin/pip install duckdb==2.0.1 "psycopg[binary]" "pyiceberg[s3fs,pyarrow]==0.12.0"
bash scripts/initial-export.sh
.venv/bin/python -m lake.export_history && .venv/bin/python -m lake.pg_sizes_history
.venv/bin/python -m lake.compare --dataset history --label exported
bash scripts/incremental.sh
bash scripts/after-incremental.sh
```

`incremental.sh` takes `EVERY` (seconds between exports) and `START` (the batch to resume from). Run anything that uses DuckDB from systemd with `HOME` set, or the extensions cannot be found.

## Notes and gotchas

`iceberg_rewrite_data_files`, `iceberg_expire_snapshots` and `iceberg_rollback_to_snapshot` are table functions, and they commit only when their result has been read to the end. The first compaction run read one row with `fetchone()` and reported 67 files rewritten while committing nothing. Its query results were discarded and the compaction, the compacted query run and the expiry were run again with `fetchall()`, after rolling orders back to its last export snapshot, which still had the 74 small files.

In a session whose time zone is not UTC, `iceberg_expire_snapshots(older_than := ...)` shifts the cutoff by the UTC offset. With a cutoff one hour back it removed 67 of 68 snapshots in the first run, and in a test with six snapshots and a cutoff after the third, a Europe/Berlin session removed five and a UTC session removed three. Every lake session here sets `TimeZone = 'UTC'`.

DuckDB uses the catalog's vended credentials by default. Lakekeeper vends none for a warehouse with STS disabled, so writes failed with "anonymous access" until the catalog was attached with `ACCESS_DELEGATION_MODE 'none'` and the S3 key came from a DuckDB secret.

`DROP TABLE` removed test tables from the catalog but left their files in the bucket.

The cold PostgreSQL runs evict the database's pages from `shared_buffers` with `pg_buffercache_evict()` and drop the OS page cache, instead of restarting the server, because the shop app writes to it all the time. Both sides ran while the shop app was writing.

## Limitations

This is one small server, one client, and data that fits in a few hundred MB as Parquet. The lake gives up what PostgreSQL is good at, which is single-row lookups, constraints, and seeing a row the moment it is committed. The export is about a minute behind the shop at best. Garage runs as a single node with no replication, so it is not a backup. The history comparison ran while the incremental exports were running, which overlapped a few query runs with a one-second export. Each comparison ran once.
