"""Confirm that OTel security metrics landed in the Zerobus Delta table.

    python verify_landed.py

Shows the row count, a breakdown by metric, and the most recent rows with
their decoded attributes -- i.e. proof the data arrived through Zerobus.
"""
from __future__ import annotations

import config
from db_sql import pick_warehouse, run_sql, workspace_client


def print_rows(cols, rows, max_width: int = 46) -> None:
    if not rows:
        print("  (no rows)")
        return
    widths = [len(c) for c in cols]
    cells = []
    for row in rows:
        r = []
        for i, v in enumerate(row):
            s = "" if v is None else str(v)
            if len(s) > max_width:
                s = s[: max_width - 1] + "…"
            widths[i] = max(widths[i], len(s))
            r.append(s)
        cells.append(r)
    print("  " + "  ".join(c.ljust(widths[i]) for i, c in enumerate(cols)))
    print("  " + "  ".join("-" * widths[i] for i in range(len(cols))))
    for r in cells:
        print("  " + "  ".join(r[i].ljust(widths[i]) for i in range(len(cols))))


def main() -> None:
    w = workspace_client()
    wh = pick_warehouse(w)
    t = config.METRICS_TABLE
    print(f"Workspace : https://{config.WORKSPACE_URL}")
    print(f"Warehouse : {wh.name}")
    print(f"Table     : {t}\n")

    _, rows = run_sql(w, wh.id, f"SELECT COUNT(*) FROM {t}", "count")
    total = rows[0][0] if rows else "0"
    print(f"Total rows in table: {total}\n")

    if str(total) == "0":
        print("No rows yet. Send some metrics first (python send_direct.py), "
              "then re-run. (Zerobus visibility latency is a few seconds.)")
        return

    print("Rows by ingestion path (resource attribute 'ingest_path'):")
    cols, rows = run_sql(
        w, wh.id,
        f"SELECT CAST(resource.attributes:ingest_path AS STRING) AS ingest_path, "
        f"COUNT(*) AS rows FROM {t} GROUP BY 1 ORDER BY rows DESC",
        "by_path",
    )
    print_rows(cols, rows)

    print("\nRows by metric type + name:")
    cols, rows = run_sql(
        w, wh.id,
        f"SELECT metric_type, name, COUNT(*) AS rows FROM {t} "
        f"GROUP BY metric_type, name ORDER BY rows DESC",
        "breakdown",
    )
    print_rows(cols, rows)

    print("\nMost recent rows (value + decoded datapoint attributes):")
    cols, rows = run_sql(
        w, wh.id,
        f"""
        SELECT date_format(time, 'HH:mm:ss') AS time,
               service_name,
               metric_type,
               name,
               COALESCE(sum.value, gauge.value, CAST(histogram.count AS DOUBLE)) AS value,
               to_json(COALESCE(sum.attributes, gauge.attributes, histogram.attributes)) AS attributes
        FROM {t}
        ORDER BY time DESC
        LIMIT 15
        """,
        "sample",
    )
    print_rows(cols, rows)
    print(f"\nData is live in Unity Catalog: {t}")


if __name__ == "__main__":
    main()
