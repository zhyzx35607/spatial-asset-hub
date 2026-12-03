"""Borrowing endpoints for room-backed physical assets."""

from __future__ import annotations

import csv
import html
import io
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from ..database import row_to_room_dict

UPCOMING_DAYS = 7


class CheckoutRequest(BaseModel):
    borrower: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")
    due_date: date
    handoff_note: str = Field(default="", max_length=1000)


class ReturnRequest(BaseModel):
    return_note: str = Field(default="", max_length=1000)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _today() -> date:
    return _now().date()


def _loan_dict(row: sqlite3.Row) -> dict:
    return dict(row)


def room_out(row: sqlite3.Row) -> dict:
    """Map a room row with its active-loan aliases to the public catalog shape."""
    item = row_to_room_dict(row)
    due_date = row["checkout_due_date"]
    today = _today()
    due_status = None
    if row["current_holder"] is not None and due_date:
        due_day = date.fromisoformat(str(due_date))
        if due_day < today:
            due_status = "overdue"
        elif due_day <= today + timedelta(days=UPCOMING_DAYS):
            due_status = "upcoming"
    item.update(
        availability="checked_out" if row["current_holder"] is not None else "available",
        current_holder=row["current_holder"],
        checkout_due_date=due_date,
        due_status=due_status,
    )
    return item


def _room_select() -> str:
    return """
        SELECT r.*, f.building_id, b.campus_id, d.name AS department_name,
               l.borrower AS current_holder, l.due_date AS checkout_due_date
        FROM rooms r
        JOIN floors f ON f.id = r.floor_id
        JOIN buildings b ON b.id = f.building_id
        LEFT JOIN departments d ON d.id = r.department_id
        LEFT JOIN checkout_loans l ON l.room_id = r.id AND l.returned_at IS NULL
    """


def register_checkout_routes(app, get_db) -> None:
    @app.get("/api/checkout/assets", tags=["Checkout"])
    def list_checkout_assets(
        availability: Literal["all", "available", "checked_out", "overdue", "upcoming"] = "all",
        conn=Depends(get_db),
    ) -> list[dict]:
        rows = conn.execute(_room_select() + " ORDER BY r.room_code ASC").fetchall()
        assets = [room_out(row) for row in rows]
        if availability == "all":
            return assets
        if availability in {"available", "checked_out"}:
            return [asset for asset in assets if asset["availability"] == availability]
        return [asset for asset in assets if asset["due_status"] == availability]

    @app.get("/api/checkout/assets/{room_id}", tags=["Checkout"])
    def get_checkout_asset(room_id: int, conn=Depends(get_db)) -> dict:
        row = conn.execute(_room_select() + " WHERE r.id = ?", (room_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Asset {room_id} not found.")
        history = conn.execute(
            "SELECT * FROM checkout_loans WHERE room_id = ? ORDER BY id DESC", (room_id,)
        ).fetchall()
        loans = [_loan_dict(loan) for loan in history]
        current_loan = next((loan for loan in loans if loan["returned_at"] is None), None)
        return {"asset": room_out(row), "current_loan": current_loan, "history": loans}

    @app.post("/api/checkout/assets/{room_id}/checkout", tags=["Checkout"], status_code=201)
    def checkout_asset(room_id: int, request: CheckoutRequest, conn=Depends(get_db)) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        if not conn.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone():
            raise HTTPException(404, f"Asset {room_id} not found.")
        if conn.execute(
            "SELECT 1 FROM checkout_loans WHERE room_id = ? AND returned_at IS NULL",
            (room_id,),
        ).fetchone():
            raise HTTPException(409, "This asset is already checked out.")
        try:
            cursor = conn.execute(
                """INSERT INTO checkout_loans
                   (room_id, borrower, checked_out_at, due_date, handoff_note)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    room_id,
                    request.borrower.strip(),
                    _now().isoformat(),
                    request.due_date.isoformat(),
                    request.handoff_note,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "This asset is already checked out.") from exc
        loan = conn.execute("SELECT * FROM checkout_loans WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return _loan_dict(loan)

    @app.post("/api/checkout/loans/{loan_id}/return", tags=["Checkout"])
    def return_asset(loan_id: int, request: ReturnRequest, conn=Depends(get_db)) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        loan = conn.execute("SELECT * FROM checkout_loans WHERE id = ?", (loan_id,)).fetchone()
        if loan is None:
            raise HTTPException(404, f"Loan {loan_id} not found.")
        if loan["returned_at"] is not None:
            raise HTTPException(409, "This loan has already been returned.")
        conn.execute(
            "UPDATE checkout_loans SET returned_at = ?, return_note = ? WHERE id = ?",
            (_now().isoformat(), request.return_note, loan_id),
        )
        return _loan_dict(conn.execute("SELECT * FROM checkout_loans WHERE id = ?", (loan_id,)).fetchone())

    @app.get("/api/checkout/due", tags=["Checkout"])
    def due_assets(
        view: Literal["overdue", "upcoming"] = "upcoming",
        conn=Depends(get_db),
    ) -> list[dict]:
        today = _today()
        if view == "overdue":
            rows = conn.execute(
                """SELECT l.*, r.room_code, r.room_name FROM checkout_loans l
                   JOIN rooms r ON r.id = l.room_id
                   WHERE l.returned_at IS NULL AND l.due_date < ?
                   ORDER BY l.due_date, r.room_code""",
                (today.isoformat(),),
            ).fetchall()
        else:
            end = (today + timedelta(days=UPCOMING_DAYS)).isoformat()
            rows = conn.execute(
                """SELECT l.*, r.room_code, r.room_name FROM checkout_loans l
                   JOIN rooms r ON r.id = l.room_id
                   WHERE l.returned_at IS NULL AND l.due_date BETWEEN ? AND ?
                   ORDER BY l.due_date, r.room_code""",
                (today.isoformat(), end),
            ).fetchall()
        results = []
        for row in rows:
            item = _loan_dict(row)
            item["loan_id"] = item["id"]
            item["status"] = view
            item["overdue_days"] = max(0, (today - date.fromisoformat(item["due_date"])).days)
            results.append(item)
        return results

    @app.get("/api/checkout/loans.csv", tags=["Checkout"])
    def export_current_loans(conn=Depends(get_db)) -> Response:
        rows = conn.execute(
            """SELECT l.id, l.room_id, r.room_code, r.room_name, l.borrower,
                      l.checked_out_at, l.due_date, l.handoff_note
               FROM checkout_loans l JOIN rooms r ON r.id = l.room_id
               WHERE l.returned_at IS NULL ORDER BY l.due_date, r.room_code"""
        ).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow((
            "loan_id", "room_id", "room_code", "room_name", "borrower",
            "checked_out_at", "due_date", "handoff_note",
        ))
        writer.writerows(tuple(row) for row in rows)
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="current_loans.csv"'},
        )

    @app.get("/api/checkout/loans/{loan_id}/receipt.html", tags=["Checkout"])
    def checkout_receipt(loan_id: int, conn=Depends(get_db)) -> HTMLResponse:
        row = conn.execute(
            """SELECT l.*, r.room_code, r.room_name FROM checkout_loans l
               JOIN rooms r ON r.id = l.room_id WHERE l.id = ?""",
            (loan_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Loan {loan_id} not found.")
        values = {key: html.escape(str(row[key] or "")) for key in row.keys()}
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Asset handoff receipt · {values['room_code']}</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; color: #172033; margin: 2rem auto; max-width: 700px; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; }} dl {{ display: grid; grid-template-columns: 10rem 1fr; gap: .7rem; }}
dt {{ color: #526079; }} dd {{ margin: 0; white-space: pre-wrap; }}
button {{ margin-top: 1.5rem; padding: .6rem 1rem; }}
@media print {{ button {{ display: none; }} body {{ margin: 0; }} }}
</style></head><body>
<h1>Asset handoff receipt</h1>
<dl><dt>Asset ID</dt><dd>{values['room_id']}</dd>
<dt>Asset</dt><dd>{values['room_code']} · {values['room_name']}</dd>
<dt>Borrower</dt><dd>{values['borrower']}</dd>
<dt>Checked out</dt><dd>{values['checked_out_at']}</dd>
<dt>Due back</dt><dd>{values['due_date']}</dd>
<dt>Handoff note</dt><dd>{values['handoff_note']}</dd>
<dt>Returned</dt><dd>{values['returned_at'] or 'Not yet returned'}</dd>
<dt>Return note</dt><dd>{values['return_note']}</dd></dl>
<button type="button" onclick="window.print()">Print receipt</button>
</body></html>"""
        return HTMLResponse(page)
