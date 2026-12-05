"""Charts for the article from results/raw/*.jsonl.   Usage: python scripts/charts.py"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, NullLocator

ROOT = Path(__file__).resolve().parent.parent
RAW, IMG = ROOT / "results" / "raw", ROOT / "images"
IMG.mkdir(exist_ok=True)

BG, INK, INK2, GRID, AXIS = "#ffffff", "#191919", "#666666", "#ececec", "#c9c9c9"
PG, LAKE, LAKE_LIGHT = "#1b64be", "#f47230", "#f9b991"
QUERY = {
    "daily_revenue": "Revenue per day",
    "hourly_last_day": "Orders per hour, last 24 hours",
    "avg_by_hour_of_day": "Average order by hour of day",
    "status_by_day": "Order status mix per day",
    "distinct_customers_per_day": "Distinct customers per day",
    "top_customers": "Top 10 customers (join)",
    "orders_without_payment": "Orders with no payment (join)",
    "one_customer": "One customer's orders",
    "one_hour": "One hour's orders",
}


def jsonl(name):
    p = RAW / name
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def style(ax):
    ax.set_facecolor(BG)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(AXIS)
    ax.tick_params(colors=INK2, labelsize=9.5, length=0)
    ax.set_axisbelow(True)


def headed(ax, title, handles, labels, sub=None):
    style(ax)
    ax.set_title(title, loc="left", fontsize=13.5, fontweight="bold", color=INK, pad=58 if sub else 34)
    if sub:
        ax.text(0, 1.0, sub, transform=ax.transAxes, fontsize=9.5, color=INK2, va="bottom")
    if handles:
        ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(-0.01, 1.0 + (0.035 if sub else 0)),
                  ncol=len(labels), frameon=False, fontsize=9.5, labelcolor=INK2, handlelength=1.2,
                  borderaxespad=0.2)


def save(fig, name):
    fig.patch.set_facecolor(BG)
    fig.tight_layout()
    fig.savefig(IMG / name, dpi=170, facecolor=BG)
    plt.close(fig)
    print("wrote images/" + name)


def secs(v):
    if v < 0.1:
        return f"{v * 1000:.0f} ms" if v >= 0.0095 else f"{v * 1000:.1f} ms"
    if v < 10:
        return f"{v:.2f} s" if v < 1 else f"{v:.1f} s"
    return f"{v:.0f} s"


def mb(b):
    return f"{b / 1e9:.2f} GB" if b >= 1e9 else f"{b / 1e6:.0f} MB"


def log_x(ax, ticks, fmt):
    ax.set_xscale("log")
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_minor_locator(NullLocator())
    ax.set_xticklabels([fmt(t) for t in ticks])
    ax.grid(axis="x", color=GRID, linewidth=0.8)


def paired_bars(rows, series, title, sub, name, ticks):
    """rows: [(label, {series_key: value})]; series: [(key, label, color)]. Horizontal, log scale."""
    n, k = len(rows), len(series)
    h = 0.8 / k
    fig, ax = plt.subplots(figsize=(9.6, 0.62 * n * k / 2 + 1.9))
    for j, (key, _, color) in enumerate(series):
        ys = [i + (j - (k - 1) / 2) * h for i in range(n)]
        vals = [r[1][key] for r in rows]
        ax.barh(ys, vals, height=h - 0.04, color=color, edgecolor=BG, linewidth=1)
        for y, v in zip(ys, vals):
            ax.text(v * 1.07, y, secs(v), va="center", fontsize=8.5, color=INK2)
    ax.set_yticks(range(n))
    ax.set_yticklabels([r[0] for r in rows], fontsize=9.5, color=INK)
    ax.invert_yaxis()
    log_x(ax, ticks, secs)
    top = max(v for r in rows for v in r[1].values())
    ax.set_xlim(min(ticks) * 0.8, max(max(ticks) * 2.2, top * 3))
    headed(ax, title, [Patch(color=c) for _, _, c in series], [l for _, l, _ in series], sub)
    save(fig, name)


def query_chart(dataset, label, title, sub, name, ticks):
    q = [d for d in jsonl("queries.jsonl") if d["dataset"] == dataset and d["label"] == label]
    warm = {(d["query"], d["engine"]): d["warm_median"] for d in q}
    rows = [(QUERY[k], {"postgres": warm[(k, "postgres")], "lake": warm[(k, "lake")]})
            for k in QUERY if (k, "postgres") in warm]
    paired_bars(rows, [("postgres", "PostgreSQL", PG), ("lake", "DuckDB on Iceberg", LAKE)],
                title, sub, name, ticks)


def small_files_chart():
    q = [d for d in jsonl("queries.jsonl") if d["dataset"] == "live" and d["engine"] == "lake"]
    cold = {(d["query"], d["label"]): d["cold"] for d in q}
    rows = [(QUERY[k], {"small": cold[(k, "small-files")], "compact": cold[(k, "compacted")]})
            for k in QUERY if (k, "compacted") in cold]
    paired_bars(rows, [("small", "74 files, 68 snapshots", LAKE_LIGHT), ("compact", "8 files after compaction", LAKE)],
                "Compaction cut the cold query times roughly in half",
                "DuckDB on the live Iceberg tables, cold run in a fresh process, seconds (log scale)",
                "small-files-cold.png", [0.1, 0.3, 1, 3])


def storage_chart():
    s = {d["label"]: d for d in jsonl("sizes.jsonl")}
    init, hist = s["after-init"], s["history"]
    rows = [
        ("Live orders\n5.6M rows", init["postgres"]["orders"], init["lake"]["orders"]["data_bytes"]),
        ("Live payments\n5.6M rows", init["postgres"]["payments"], init["lake"]["payments"]["data_bytes"]),
        ("History orders\n22.2M rows", hist["postgres"]["orders"], hist["lake"]["orders"]["data_bytes"]),
    ]
    fig, ax = plt.subplots(figsize=(9.6, 4.2))
    h = 0.36
    for i, (label, pg, lake) in enumerate(rows):
        t, x = pg["table_bytes"], pg["index_bytes"]
        ax.barh(i - h / 2 - 0.01, t, height=h, color=PG, edgecolor=BG, linewidth=2)
        ax.barh(i - h / 2 - 0.01, x, left=t, height=h, color="#84b9f3", edgecolor=BG, linewidth=2)
        ax.text(t + x + 3e7, i - h / 2 - 0.01, f"{mb(t + x)}  ({mb(x)} indexes)", va="center", fontsize=9, color=INK2)
        ax.barh(i + h / 2 + 0.01, lake, height=h, color=LAKE, edgecolor=BG, linewidth=2)
        ax.text(lake + 3e7, i + h / 2 + 0.01, mb(lake), va="center", fontsize=9, color=INK2)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows], fontsize=9.5, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, 3.4e9)
    ax.xaxis.set_major_locator(FixedLocator([0, 1e9, 2e9, 3e9]))
    ax.set_xticklabels(["0", "1 GB", "2 GB", "3 GB"])
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    headed(ax, "The lake keeps the same rows in about a seventh of the space",
           [Patch(color=PG), Patch(color="#84b9f3"), Patch(color=LAKE)],
           ["PostgreSQL table", "PostgreSQL indexes", "Iceberg Parquet files"])
    save(fig, "storage.png")


def batches_chart():
    rows = [d for d in jsonl("exports.jsonl") if d["kind"] == "incr"][:65]
    xs = list(range(1, len(rows) + 1))
    total = [d["seconds"] for d in rows]
    prod = [d["products"]["seconds"] for d in rows]
    orders = [d["orders"]["seconds"] for d in rows]
    fig, ax = plt.subplots(figsize=(9.6, 4.3))
    ax.plot(xs, total, color=INK, linewidth=2, label="Whole export")
    ax.plot(xs, prod, color=LAKE, linewidth=2, label="Replacing products")
    ax.plot(xs, orders, color=PG, linewidth=2, label="Appending new orders")
    for x in (30, 60):
        ax.axvline(x, color=AXIS, linewidth=1, linestyle=(0, (3, 3)))
    ax.text(29.5, 0.35, "ADD COLUMN", fontsize=8.5, color=INK2, ha="right")
    ax.text(59.5, 0.35, "RENAME", fontsize=8.5, color=INK2, ha="right")
    ax.set_xlim(0, 66)
    ax.set_ylim(0, 8)
    ax.set_xlabel("Export batch", fontsize=9.5, color=INK2)
    ax.set_ylabel("Seconds", fontsize=9.5, color=INK2)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    headed(ax, "Each export got slower as small files and delete files piled up",
           [Line2D([], [], color=c, linewidth=2) for c in (INK, LAKE, PG)],
           ["Whole export", "Replacing products", "Appending new orders"])
    save(fig, "export-batches.png")


def main():
    storage_chart()
    query_chart("history", "exported", "The lake wins every query but one on two years of orders",
                "22.2 million orders, warm median of five runs, seconds (log scale)",
                "queries-history.png", [0.001, 0.01, 0.1, 1, 10])
    query_chart("live", "compacted", "On the live week, PostgreSQL wins the two queries its indexes answer",
                "5.6 million orders, compacted lake, warm median of five runs, seconds (log scale)",
                "queries-live.png", [0.001, 0.01, 0.1, 1, 10])
    small_files_chart()
    batches_chart()


if __name__ == "__main__":
    main()
