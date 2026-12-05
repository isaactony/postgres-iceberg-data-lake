"""Record the size of the shop (history) database tables next to their lake copies."""
import psycopg

from lake.common import lake, pg_dsn, record


def main():
    with psycopg.connect(pg_dsn("shop")) as c:
        pg = {r[0]: {"table_bytes": r[1], "index_bytes": r[2]} for r in c.execute(
            """SELECT relname, pg_table_size(oid), pg_indexes_size(oid) FROM pg_class
               WHERE relname IN ('orders', 'customers') AND relkind = 'r'""").fetchall()}
    con = lake()
    lk = {}
    for t in ["orders", "customers"]:
        files, size = con.execute(
            f"SELECT count(*), sum(file_size_in_bytes) FROM iceberg_files(lake.history.{t})").fetchone()
        lk[t] = {"data_files": files, "data_bytes": size}
    print(record("sizes", label="history", postgres=pg, lake=lk))


if __name__ == "__main__":
    main()
