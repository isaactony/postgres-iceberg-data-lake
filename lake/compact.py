"""Compact the live tables with iceberg_rewrite_data_files and record files before and after.

    python -m lake.compact
"""
import time

from lake.common import lake, record

TABLES = ["orders", "payments", "customers", "products"]


def files(con, t):
    return con.execute(
        f"""SELECT count(*) FILTER (WHERE content = 0), count(*) FILTER (WHERE content <> 0),
                   coalesce(sum(file_size_in_bytes), 0)
            FROM iceberg_files(lake.shop.{t})""").fetchone()


def main():
    con = lake()
    for t in TABLES:
        before = files(con, t)
        t0 = time.perf_counter()
        # fetchall, not fetchone: the rewrite only commits once its result has been read to the end
        r = con.execute(f"SELECT * FROM iceberg_rewrite_data_files('lake.shop.{t}')").fetchall()[0]
        secs = time.perf_counter() - t0
        after = files(lake(), t)  # a new connection, so the file list is not cached
        print(record("compaction", table=t, seconds=round(secs, 2),
                     data_files_before=before[0], delete_files_before=before[1], bytes_before=before[2],
                     data_files_after=after[0], delete_files_after=after[1], bytes_after=after[2],
                     rewritten=r[0], added=r[1], removed_delete_files=r[4]))


if __name__ == "__main__":
    main()
