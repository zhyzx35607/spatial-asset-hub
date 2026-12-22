"""已登记设备的借用与归还接口。"""

from __future__ import annotations

import csv
import html
import io
import sqlite3
from datetime import date
from typing import Literal

from fastapi import Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from spatial_asset_hub.asset_checkout import (
    AssetAlreadyCheckedOut,
    AssetNotFound,
    CheckoutError,
    LoanAlreadyReturned,
    LoanNotFound,
    asset_detail as read_asset_detail,
    checkout_asset as record_checkout,
    list_assets as read_assets,
    list_loans as read_loans,
    return_asset as record_return,
    update_due_date,
)

from backend.app.qr_auth import Principal

CHECKOUT_ROLES = ("admin", "manager", "requester")


class CheckoutRequest(BaseModel):
    borrower: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")
    handled_by: str = Field(default="", max_length=120)
    contact_note: str = Field(default="", max_length=1000)
    due_date: date
    handoff_note: str = Field(default="", max_length=1000)


class DueDateUpdateRequest(BaseModel):
    due_date: date
    change_note: str = Field(default="", max_length=1000)


class ReturnRequest(BaseModel):
    handled_by: str = Field(default="", max_length=120)
    return_note: str = Field(default="", max_length=1000)


def _loan_dict(row: sqlite3.Row) -> dict:
    return dict(row)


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
        asset_type: str = Query(default="", max_length=100),
        tag: str = Query(default="", max_length=100),
        file_format: str = Query(default="", max_length=100),
        preview_status: Literal["available", "missing"] | None = None,
        conn=Depends(get_db),
    ) -> list[dict]:
        return read_assets(
            conn,
            availability=availability,
            query=q,
            asset_type=asset_type,
            tag=tag,
            file_format=file_format,
            preview_status=preview_status,
        )

    @app.get("/api/equipment-checkout/assets/{asset_id}", tags=["设备借用"])
    def get_asset(asset_id: str, conn=Depends(get_db)) -> dict:
        try:
            return read_asset_detail(conn, asset_id)
        except AssetNotFound as exc:
            raise HTTPException(404, str(exc)) from exc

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
        try:
            return record_checkout(
                conn,
                asset_id,
                request.borrower,
                request.due_date,
                contact_note=request.contact_note,
                handoff_note=request.handoff_note,
                handled_by=principal.username,
            )
        except AssetNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except AssetAlreadyCheckedOut as exc:
            raise _conflict(conn, asset_id) from exc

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
        try:
            returned_loan = record_return(
                conn,
                loan_id,
                return_note=request.return_note,
                return_handled_by=principal.username,
            )
        except LoanNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except LoanAlreadyReturned as exc:
            raise HTTPException(409, str(exc)) from exc
        # The page reloads the asset immediately after this response. Commit
        # before sending success so its follow-up GET cannot read stale state.
        conn.commit()
        return returned_loan

    @app.patch("/api/equipment-checkout/loans/{loan_id}", tags=["设备借用"])
    def extend_checkout(
        loan_id: int,
        request: DueDateUpdateRequest,
        principal: Principal = Depends(auth.require_roles(*CHECKOUT_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        try:
            return update_due_date(
                conn,
                loan_id,
                request.due_date,
                updated_by=principal.username,
                change_note=request.change_note,
            )
        except LoanNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except LoanAlreadyReturned as exc:
            raise HTTPException(409, str(exc)) from exc
        except CheckoutError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/equipment-checkout/due", tags=["设备借用"])
    def due_assets(
        view: Literal["overdue", "upcoming"] = "upcoming",
        conn=Depends(get_db),
    ) -> list[dict]:
        return read_loans(conn, status=view)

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
        try:
            return read_loans(
                conn,
                borrower=borrower,
                due_from=due_from,
                due_to=due_to,
                status=status,
            )
        except CheckoutError as exc:
            raise HTTPException(422, str(exc)) from exc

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
        try:
            rows = read_loans(
                conn,
                borrower=borrower,
                due_from=due_from,
                due_to=due_to,
                status=status,
            )
        except CheckoutError as exc:
            raise HTTPException(422, str(exc)) from exc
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
