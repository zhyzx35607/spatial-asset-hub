"""已登记设备的借用与归还接口。"""

from __future__ import annotations

import csv
import html
import io
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from backend.app.qr_auth import Principal

UPCOMING_DAYS = 7
CHECKOUT_ROLES = ("admin", "manager", "requester")


class CheckoutRequest(BaseModel):
    borrower: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")
    handled_by: str = Field(default="", max_length=120)
    due_date: date
    handoff_note: str = Field(default="", max_length=1000)


class ReturnRequest(BaseModel):
    handled_by: str = Field(default="", max_length=120)
    return_note: str = Field(default="", max_length=1000)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _today() -> date:
    return _now().date()


def _loan_dict(row: sqlite3.Row) -> dict:
    return dict(row)


def _loan_status(loan: dict, today: date) -> str:
    if loan["returned_at"] is not None:
        return "returned"
    due_day = date.fromisoformat(str(loan["due_date"]))
    if due_day < today:
        return "overdue"
    if due_day <= today + timedelta(days=UPCOMING_DAYS):
        return "upcoming"
    return "checked_out"


def _filtered_loan_rows(
    conn: sqlite3.Connection,
    borrower: str,
    due_from: date | None,
    due_to: date | None,
    status: str,
) -> list[sqlite3.Row]:
    conditions: list[str] = []
    params: list[str] = []
    today = _today()
    if status == "checked_out":
        conditions.append("l.returned_at IS NULL")
    elif status == "upcoming":
        conditions.extend(
            ("l.returned_at IS NULL", "l.due_date BETWEEN ? AND ?")
        )
        params.extend(
            (
                today.isoformat(),
                (today + timedelta(days=UPCOMING_DAYS)).isoformat(),
            )
        )
    elif status == "overdue":
        conditions.extend(("l.returned_at IS NULL", "l.due_date < ?"))
        params.append(today.isoformat())
    elif status == "returned":
        conditions.append("l.returned_at IS NOT NULL")
    if due_from is not None:
        conditions.append("l.due_date >= ?")
        params.append(due_from.isoformat())
    if due_to is not None:
        conditions.append("l.due_date <= ?")
        params.append(due_to.isoformat())
    if borrower.strip():
        conditions.append("lower(l.borrower) LIKE ? ESCAPE '\\'")
        escaped = borrower.strip().casefold().replace("\\", "\\\\")
        escaped = escaped.replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return conn.execute(
        f"""SELECT l.*, a.name, a.asset_type, a.serial_number,
                      a.assigned_room_id, r.room_code AS assigned_room_code,
                      r.room_name AS assigned_room_name
               FROM equipment_loans l
               JOIN room_assets a ON a.asset_id = l.asset_id
               LEFT JOIN rooms r ON r.id = a.assigned_room_id
               {where}
               ORDER BY l.due_date, a.asset_id, l.id DESC""",
        params,
    ).fetchall()


def _loan_list_item(row: sqlite3.Row, today: date) -> dict:
    item = _loan_dict(row)
    item["loan_id"] = item["id"]
    item["status"] = _loan_status(item, today)
    item["overdue_days"] = (
        max(0, (today - date.fromisoformat(str(item["due_date"]))).days)
        if item["returned_at"] is None
        else 0
    )
    return item


def _asset_select() -> str:
    return """
        SELECT a.asset_id, a.name, a.asset_type, a.serial_number, a.assigned_room_id,
               r.room_code AS assigned_room_code, r.room_name AS assigned_room_name,
               l.id AS current_loan_id, l.borrower AS current_holder,
               l.handled_by AS current_handler,
               l.due_date AS checkout_due_date
        FROM room_assets a
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        LEFT JOIN equipment_loans l ON l.asset_id = a.asset_id AND l.returned_at IS NULL
    """


def _asset_dict(row: sqlite3.Row) -> dict:
    due_date = row["checkout_due_date"]
    due_status = None
    if due_date:
        due_day = date.fromisoformat(str(due_date))
        today = _today()
        if due_day < today:
            due_status = "overdue"
        elif due_day <= today + timedelta(days=UPCOMING_DAYS):
            due_status = "upcoming"
    return {
        "asset_id": str(row["asset_id"]),
        "name": str(row["name"]),
        "asset_type": str(row["asset_type"]),
        "serial_number": str(row["serial_number"]),
        "assigned_room_id": int(row["assigned_room_id"])
        if row["assigned_room_id"] is not None
        else None,
        "assigned_room_code": row["assigned_room_code"],
        "assigned_room_name": row["assigned_room_name"],
        "availability": "checked_out"
        if row["current_loan_id"] is not None
        else "available",
        "current_holder": row["current_holder"],
        "current_handler": row["current_handler"],
        "checkout_due_date": due_date,
        "due_status": due_status,
        "current_loan_id": row["current_loan_id"],
    }


def _conflict(conn: sqlite3.Connection, asset_id: str) -> HTTPException:
    loan = conn.execute(
        "SELECT * FROM equipment_loans WHERE asset_id = ? AND returned_at IS NULL",
        (asset_id,),
    ).fetchone()
    current_loan = _loan_dict(loan) if loan is not None else None
    receipt_url = (
        f"/api/equipment-checkout/loans/{current_loan['id']}/receipt.html"
        if current_loan is not None
        else None
    )
    return HTTPException(
        status_code=409,
        detail={
            "message": "该设备尚未归还，请先完成归还登记。",
            "current_loan": current_loan,
            "receipt_url": receipt_url,
        },
    )


def register_equipment_checkout_routes(app, get_db, auth) -> None:
    @app.get("/api/equipment-checkout/assets", tags=["设备借用"])
    def list_assets(
        availability: Literal[
            "all", "available", "checked_out", "overdue", "upcoming"
        ] = "all",
        q: str = "",
        conn=Depends(get_db),
    ) -> list[dict]:
        rows = conn.execute(_asset_select() + " ORDER BY a.asset_id").fetchall()
        assets = [_asset_dict(row) for row in rows]
        if availability == "available":
            assets = [asset for asset in assets if asset["availability"] == "available"]
        elif availability == "checked_out":
            assets = [
                asset for asset in assets if asset["availability"] == "checked_out"
            ]
        elif availability in {"overdue", "upcoming"}:
            assets = [asset for asset in assets if asset["due_status"] == availability]
        query = q.strip().casefold()
        if query:
            assets = [
                asset
                for asset in assets
                if any(
                    query in str(asset[field] or "").casefold()
                    for field in (
                        "asset_id",
                        "name",
                        "asset_type",
                        "serial_number",
                        "assigned_room_code",
                        "assigned_room_name",
                        "current_holder",
                    )
                )
            ]
        return assets

    @app.get("/api/equipment-checkout/assets/{asset_id}", tags=["设备借用"])
    def get_asset(asset_id: str, conn=Depends(get_db)) -> dict:
        row = conn.execute(
            _asset_select() + " WHERE a.asset_id = ?", (asset_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"未找到设备 {asset_id}。")
        history = conn.execute(
            "SELECT * FROM equipment_loans WHERE asset_id = ? ORDER BY id DESC",
            (asset_id,),
        ).fetchall()
        loans = [_loan_dict(loan) for loan in history]
        current_loan = next(
            (loan for loan in loans if loan["returned_at"] is None), None
        )
        return {
            "asset": _asset_dict(row),
            "current_loan": current_loan,
            "history": loans,
        }

    @app.post(
        "/api/equipment-checkout/assets/{asset_id}/checkout",
        tags=["设备借用"],
        status_code=201,
    )
    def checkout_asset(
        asset_id: str,
        request: CheckoutRequest,
        principal: Principal = Depends(auth.require_roles(*CHECKOUT_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute(
            "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone():
            raise HTTPException(404, f"未找到设备 {asset_id}。")
        if conn.execute(
            "SELECT 1 FROM equipment_loans WHERE asset_id = ? AND returned_at IS NULL",
            (asset_id,),
        ).fetchone():
            raise _conflict(conn, asset_id)
        try:
            cursor = conn.execute(
                """INSERT INTO equipment_loans
                   (asset_id, borrower, handled_by, checked_out_at, due_date, handoff_note)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    asset_id,
                    request.borrower.strip(),
                    principal.username,
                    _now().isoformat(),
                    request.due_date.isoformat(),
                    request.handoff_note,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise _conflict(conn, asset_id) from exc
        return _loan_dict(
            conn.execute(
                "SELECT * FROM equipment_loans WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        )

    @app.post(
        "/api/equipment-checkout/loans/{loan_id}/return", tags=["设备借用"]
    )
    def return_asset(
        loan_id: int,
        request: ReturnRequest,
        principal: Principal = Depends(auth.require_roles(*CHECKOUT_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        loan = conn.execute(
            "SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)
        ).fetchone()
        if loan is None:
            raise HTTPException(404, f"未找到借用记录 {loan_id}。")
        if loan["returned_at"] is not None:
            raise HTTPException(409, "该设备已登记归还。")
        conn.execute(
            """UPDATE equipment_loans
               SET returned_at = ?, return_note = ?, return_handled_by = ?
               WHERE id = ?""",
            (
                _now().isoformat(),
                request.return_note,
                principal.username,
                loan_id,
            ),
        )
        returned_loan = _loan_dict(
            conn.execute(
                "SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)
            ).fetchone()
        )
        # The page reloads the asset immediately after this response. Commit
        # before sending success so its follow-up GET cannot read stale state.
        conn.commit()
        return returned_loan

    @app.get("/api/equipment-checkout/due", tags=["设备借用"])
    def due_assets(
        view: Literal["overdue", "upcoming"] = "upcoming",
        conn=Depends(get_db),
    ) -> list[dict]:
        today = _today()
        if view == "overdue":
            rows = conn.execute(
                """SELECT l.*, a.name, a.asset_type, a.serial_number, a.assigned_room_id,
                          r.room_code AS assigned_room_code, r.room_name AS assigned_room_name
                   FROM equipment_loans l
                   JOIN room_assets a ON a.asset_id = l.asset_id
                   LEFT JOIN rooms r ON r.id = a.assigned_room_id
                   WHERE l.returned_at IS NULL AND l.due_date < ?
                   ORDER BY l.due_date, a.asset_id""",
                (today.isoformat(),),
            ).fetchall()
        else:
            end = (today + timedelta(days=UPCOMING_DAYS)).isoformat()
            rows = conn.execute(
                """SELECT l.*, a.name, a.asset_type, a.serial_number, a.assigned_room_id,
                          r.room_code AS assigned_room_code, r.room_name AS assigned_room_name
                   FROM equipment_loans l
                   JOIN room_assets a ON a.asset_id = l.asset_id
                   LEFT JOIN rooms r ON r.id = a.assigned_room_id
                   WHERE l.returned_at IS NULL AND l.due_date BETWEEN ? AND ?
                   ORDER BY l.due_date, a.asset_id""",
                (today.isoformat(), end),
            ).fetchall()
        result = []
        for row in rows:
            item = _loan_dict(row)
            item["loan_id"] = item["id"]
            item["status"] = view
            item["overdue_days"] = max(
                0, (today - date.fromisoformat(item["due_date"])).days
            )
            result.append(item)
        return result

    @app.get("/api/equipment-checkout/loans", tags=["设备借用"])
    def list_loans(
        borrower: str = "",
        due_from: date | None = None,
        due_to: date | None = None,
        status: Literal[
            "all", "checked_out", "upcoming", "overdue", "returned"
        ] = "checked_out",
        conn=Depends(get_db),
    ) -> list[dict]:
        if due_from is not None and due_to is not None and due_from > due_to:
            raise HTTPException(422, "起始到期日不能晚于结束到期日。")
        today = _today()
        return [
            _loan_list_item(row, today)
            for row in _filtered_loan_rows(conn, borrower, due_from, due_to, status)
        ]

    @app.get("/api/equipment-checkout/loans.csv", tags=["设备借用"])
    def export_current_loans(
        borrower: str = "",
        due_from: date | None = None,
        due_to: date | None = None,
        status: Literal[
            "all", "checked_out", "upcoming", "overdue", "returned"
        ] = "checked_out",
        conn=Depends(get_db),
    ) -> Response:
        if due_from is not None and due_to is not None and due_from > due_to:
            raise HTTPException(422, "起始到期日不能晚于结束到期日。")
        today = _today()
        rows = [
            _loan_list_item(row, today)
            for row in _filtered_loan_rows(conn, borrower, due_from, due_to, status)
        ]
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            (
                "loan_id",
                "asset_id",
                "name",
                "asset_type",
                "serial_number",
                "assigned_room_id",
                "assigned_room_code",
                "borrower",
                "handled_by",
                "checked_out_at",
                "due_date",
                "handoff_note",
                "returned_at",
                "return_handled_by",
                "return_note",
                "status",
            )
        )
        writer.writerows(
            (
                row["id"],
                row["asset_id"],
                row["name"],
                row["asset_type"],
                row["serial_number"],
                row["assigned_room_id"],
                row["assigned_room_code"],
                row["borrower"],
                row["handled_by"],
                row["checked_out_at"],
                row["due_date"],
                row["handoff_note"],
                row["returned_at"],
                row["return_handled_by"],
                row["return_note"],
                row["status"],
            )
            for row in rows
        )
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="equipment_loans.csv"'
            },
        )

    @app.get(
        "/api/equipment-checkout/loans/{loan_id}/receipt.html",
        tags=["设备借用"],
    )
    def checkout_receipt(loan_id: int, conn=Depends(get_db)) -> HTMLResponse:
        row = conn.execute(
            """SELECT l.*, a.name, a.asset_type, a.serial_number
               FROM equipment_loans l JOIN room_assets a ON a.asset_id = l.asset_id
               WHERE l.id = ?""",
            (loan_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"未找到借用记录 {loan_id}。")
        values = {key: html.escape(str(row[key] or "")) for key in row.keys()}
        page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>设备借出登记 · {values["asset_id"]}</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; color: #172033; margin: 2rem auto; max-width: 700px; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; }} dl {{ display: grid; grid-template-columns: 10rem 1fr; gap: .7rem; }}
dt {{ color: #526079; }} dd {{ margin: 0; white-space: pre-wrap; }}
button {{ margin-top: 1.5rem; padding: .6rem 1rem; }}
@media print {{ button {{ display: none; }} body {{ margin: 0; }} }}
</style></head><body>
<h1>设备借还记录</h1>
<dl><dt>资产编号</dt><dd>{values["asset_id"]}</dd>
<dt>设备名称</dt><dd>{values["name"]} · {values["asset_type"]}</dd>
<dt>借用人</dt><dd>{values["borrower"]}</dd>
<dt>借出经办人</dt><dd>{values["handled_by"]}</dd>
<dt>借出时间</dt><dd>{values["checked_out_at"]}</dd>
<dt>预计归还日</dt><dd>{values["due_date"]}</dd>
<dt>借出备注</dt><dd>{values["handoff_note"]}</dd>
<dt>归还时间</dt><dd>{values["returned_at"] or "尚未归还"}</dd>
<dt>归还经办人</dt><dd>{values["return_handled_by"]}</dd>
<dt>归还备注</dt><dd>{values["return_note"]}</dd></dl>
<button type="button" onclick="window.print()">打印记录</button>
</body></html>"""
        return HTMLResponse(page)
