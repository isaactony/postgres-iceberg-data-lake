"""The reporting queries, written once and filled in for PostgreSQL or the lake.

Every query is bounded by a fixed cutoff so PostgreSQL (which keeps receiving orders)
and the lake answer over exactly the same rows. Both sides run with TimeZone = UTC.

Placeholders: {orders} {payments} {customers} {total} {T}
"""

DATASETS = {
    # The live shop: one week of orders, exported by the incremental job.
    "live": {
        "pg_db": "alertshop",
        "T": "2026-12-05 06:21:47+00",
        "pg": {"orders": "orders", "payments": "payments", "customers": "customers", "total": "total"},
        "lake": {"orders": "lake.shop.orders", "payments": "lake.shop.payments",
                 "customers": "lake.shop.customers", "total": "order_total"},
    },
    # Two years of history from the older shop database, exported once.
    "history": {
        "pg_db": "shop",
        "T": "2026-11-27 00:00:00+00",
        "pg": {"orders": "orders", "payments": None, "customers": "customers", "total": "total"},
        "lake": {"orders": "lake.history.orders", "payments": None,
                 "customers": "lake.history.customers", "total": "total"},
    },
}

QUERIES = [
    ("daily_revenue", "Revenue per day",
     """SELECT date_trunc('day', created_at) AS d, count(*) AS orders, sum({total}) AS revenue
        FROM {orders} WHERE created_at < '{T}' GROUP BY 1 ORDER BY 1"""),
    ("hourly_last_day", "Orders per hour, last 24 hours",
     """SELECT date_trunc('hour', created_at) AS h, count(*) AS orders, sum({total}) AS revenue
        FROM {orders}
        WHERE created_at >= TIMESTAMPTZ '{T}' - INTERVAL '1 day' AND created_at < '{T}'
        GROUP BY 1 ORDER BY 1"""),
    ("avg_by_hour_of_day", "Average order by hour of day",
     """SELECT extract(hour FROM created_at) AS hr, round(avg({total}), 2) AS avg_total
        FROM {orders} WHERE created_at < '{T}' GROUP BY 1 ORDER BY 1"""),
    ("status_by_day", "Order status mix per day",
     """SELECT date_trunc('day', created_at) AS d, status, count(*) AS n
        FROM {orders} WHERE created_at < '{T}' GROUP BY 1, 2 ORDER BY 1, 2"""),
    ("distinct_customers_per_day", "Distinct customers per day",
     """SELECT date_trunc('day', created_at) AS d, count(DISTINCT customer_id) AS customers
        FROM {orders} WHERE created_at < '{T}' GROUP BY 1 ORDER BY 1"""),
    ("top_customers", "Top 10 customers by spend (join)",
     """SELECT c.email, count(*) AS orders, sum(o.{total}) AS spent
        FROM {orders} o JOIN {customers} c ON c.id = o.customer_id
        WHERE o.created_at < '{T}'
        GROUP BY c.email ORDER BY spent DESC, c.email LIMIT 10"""),
    ("orders_without_payment", "Orders with no payment row (join)",
     """SELECT count(*) AS missing
        FROM {orders} o LEFT JOIN {payments} p ON p.order_id = o.id
        WHERE o.created_at < '{T}' AND p.id IS NULL"""),
    ("one_customer", "One customer's orders",
     """SELECT count(*) AS orders, sum({total}) AS spent
        FROM {orders} WHERE customer_id = 4242 AND created_at < '{T}'"""),
    ("one_hour", "One hour's orders",
     """SELECT count(*) AS orders, sum({total}) AS revenue
        FROM {orders}
        WHERE created_at >= TIMESTAMPTZ '{T}' - INTERVAL '3 hours'
          AND created_at <  TIMESTAMPTZ '{T}' - INTERVAL '2 hours'"""),
]


def sql_for(dataset, side, qid):
    ds = DATASETS[dataset]
    names = ds[side]
    for q, _, text in QUERIES:
        if q == qid:
            if "{payments}" in text and not names["payments"]:
                return None
            return text.format(T=ds["T"], **names)
    raise KeyError(qid)
