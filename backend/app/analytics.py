"""Historical utilization, maintenance SLA and audit report rendering."""

import csv
import io
from datetime import date, datetime, timedelta
from html import escape


def capture_utilization(conn):
    conn.execute("""
        INSERT OR REPLACE INTO utilization_history
        SELECT date('now'), f.id, COALESCE(SUM(r.usable_area_sqm), 0),
               COALESCE(SUM(CASE WHEN r.status IN ('occupied','reserved','leased_out')
                                 THEN r.usable_area_sqm ELSE 0 END), 0)
        FROM floors f LEFT JOIN rooms r ON r.floor_id = f.id GROUP BY f.id
    """)


def utilization_series(conn, start, end, floor_id=None):
    rows = conn.execute(
        "SELECT * FROM utilization_history WHERE day <= ? AND (? IS NULL OR floor_id = ?) ORDER BY day, floor_id",
        (end.isoformat(), floor_id, floor_id),
    )
    history = iter(rows)
    pending = next(history, None)
    floors = {}
    result = []
    for offset in range((end - start).days + 1):
        day = (start + timedelta(days=offset)).isoformat()
        while pending is not None and pending["day"] <= day:
            floors[pending["floor_id"]] = pending["total"], pending["active"]
            pending = next(history, None)
        if floors:
            total = sum(pair[0] for pair in floors.values())
            active = sum(pair[1] for pair in floors.values())
            result.append(dict(day=day, total_sqm=round(total, 2), active_sqm=round(active, 2),
                               utilization_pct=round(active / total * 100, 2) if total else 0))
    return result


def maintenance_sla(conn, now, hours):
    orders = conn.execute("""
        SELECT w.id, w.workflow_no, r.room_code, w.status,
               MIN(CASE WHEN a.to_status = 'submitted' THEN a.created_at END) AS submitted_at,
               MAX(CASE WHEN a.to_status = 'executed' THEN a.created_at END) AS executed_at
        FROM workflow_orders w JOIN rooms r ON w.room_id = r.id
        LEFT JOIN audit_logs a ON a.entity_id = w.id AND a.entity_type = 'workflow_order'
        WHERE w.workflow_type = 'maintenance_order' AND w.status IN ('submitted','approved','executed')
        GROUP BY w.id ORDER BY w.id
    """)
    result = []
    for row in orders:
        if not row["submitted_at"]:
            continue
        due = datetime.fromisoformat(row["submitted_at"]) + timedelta(hours=hours)
        closed = datetime.fromisoformat(row["executed_at"]) if row["executed_at"] else None
        overdue = max(0.0, ((closed or now) - due).total_seconds() / 3600)
        result.append(dict(**dict(row), due_at=due.isoformat(), breached=overdue > 0,
                           overdue_hours=round(overdue, 2)))
    return result


def report_csv(rows, columns):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([
            "'" + value if isinstance(value := row.get(key), str) and value.lstrip().startswith(
                ("=", "+", "-", "@")
            ) else value for key in columns
        ])
    return "\ufeff" + output.getvalue()


def printable_report(rows, columns, title):
    headings = "".join(f"<th>{escape(key)}</th>" for key in columns)
    body = "".join("<tr>" + "".join(
        f"<td>{escape(str(row.get(key, '')) if row.get(key) is not None else '')}</td>" for key in columns
    ) + "</tr>" for row in rows)
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f"<title>{escape(title)}</title><style>body{{font:14px sans-serif}}"
        "table{border-collapse:collapse}td,th{border:1px solid #aaa;padding:6px}"
        "thead{display:table-header-group}tr{break-inside:avoid}</style>"
        f"<h1>{escape(title)}</h1><p>Generated {date.today().isoformat()}</p>"
        f"<table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></html>"
    )
