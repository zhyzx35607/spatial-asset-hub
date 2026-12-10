"""Room asset catalog lookup and snapshot-based physical audit endpoints."""

import csv
import html
import io
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote, urlencode

from fastapi import Depends, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class CreateAuditRequest(BaseModel):
    room_id: int = Field(gt=0)


class UpdateAuditEntryRequest(BaseModel):
    status: Literal["pending", "found", "not_found"]
    observation: str = Field(default="", max_length=500)


class UnexpectedAssetRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=100)
    observation: str = Field(default="", max_length=500)


def _asset_dict(row: sqlite3.Row) -> dict:
    due_date = row["checkout_due_date"]
    current_holder = row["current_holder"]
    due_status = None
    if current_holder is not None and due_date:
        due_day = date.fromisoformat(str(due_date))
        today = datetime.now(UTC).date()
        if due_day < today:
            due_status = "overdue"
        elif due_day <= today + timedelta(days=7):
            due_status = "upcoming"
    latest_movement = None
    if row["latest_movement_id"] is not None:
        source_room_id = row["latest_source_room_id"]
        target_room_id = row["latest_target_room_id"]
        latest_movement = {
            "id": int(row["latest_movement_id"]),
            "moved_at": str(row["latest_moved_at"]),
            "source_room_id": int(source_room_id) if source_room_id is not None else None,
            "source_room_code": str(row["latest_source_room_code"]),
            "source_room_name": str(row["latest_source_room_name"]),
            "target_room_id": int(target_room_id) if target_room_id is not None else None,
            "target_room_code": str(row["latest_target_room_code"]),
            "target_room_name": str(row["latest_target_room_name"]),
        }
    return {
        "asset_id": str(row["asset_id"]),
        "name": str(row["name"]),
        "asset_type": str(row["asset_type"]),
        "serial_number": str(row["serial_number"]),
        "condition_status": str(row["condition_status"]),
        "assigned_room_id": int(row["assigned_room_id"])
        if row["assigned_room_id"] is not None
        else None,
        "assigned_room_code": str(row["assigned_room_code"])
        if row["assigned_room_code"] is not None
        else None,
        "assigned_room_name": str(row["assigned_room_name"])
        if row["assigned_room_name"] is not None
        else None,
        "availability": "checked_out" if current_holder is not None else "available",
        "current_holder": str(current_holder) if current_holder is not None else None,
        "checkout_due_date": str(due_date) if due_date is not None else None,
        "due_status": due_status,
        "current_loan_id": int(row["current_loan_id"])
        if row["current_loan_id"] is not None
        else None,
        "latest_movement": latest_movement,
    }


def _asset_select() -> str:
    return """
        SELECT a.*, r.room_code AS assigned_room_code, r.room_name AS assigned_room_name,
               l.borrower AS current_holder, l.due_date AS checkout_due_date,
               l.id AS current_loan_id,
               m.id AS latest_movement_id, m.moved_at AS latest_moved_at,
               m.source_room_id AS latest_source_room_id,
               m.source_room_code AS latest_source_room_code,
               m.source_room_name AS latest_source_room_name,
               m.target_room_id AS latest_target_room_id,
               m.target_room_code AS latest_target_room_code,
               m.target_room_name AS latest_target_room_name
        FROM room_assets a
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        LEFT JOIN equipment_loans l ON l.asset_id = a.asset_id AND l.returned_at IS NULL
        LEFT JOIN asset_movements m ON m.id = (
            SELECT movement.id FROM asset_movements movement
            WHERE movement.asset_id = a.asset_id
            ORDER BY movement.moved_at DESC, movement.id DESC LIMIT 1
        )
    """


def _get_audit(conn: sqlite3.Connection, audit_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT a.*, r.room_code, r.room_name
        FROM room_audits a JOIN rooms r ON r.id = a.room_id
        WHERE a.id = ?
        """,
        (audit_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Room audit {audit_id} not found.")
    return row


def _counts(conn: sqlite3.Connection, audit_id: int, room_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT expected_room_id, status FROM room_audit_entries WHERE audit_id = ?",
        (audit_id,),
    ).fetchall()
    expected = [row for row in rows if row["expected_room_id"] == room_id and row["status"] != "unexpected"]
    return {
        "expected": len(expected),
        "found": sum(row["status"] == "found" for row in expected),
        "not_found": sum(row["status"] == "not_found" for row in expected),
        "pending": sum(row["status"] == "pending" for row in expected),
        "unexpected": sum(row["status"] == "unexpected" for row in rows),
    }


def _audit_detail(conn: sqlite3.Connection, audit_id: int) -> dict:
    audit = _get_audit(conn, audit_id)
    entries = conn.execute(
        """
        SELECT e.*, a.asset_id AS catalog_asset_id, a.name AS catalog_name,
               a.asset_type AS catalog_asset_type, a.serial_number AS catalog_serial_number,
               a.assigned_room_id, r.room_code AS assigned_room_code,
               r.room_name AS assigned_room_name
        FROM room_audit_entries e
        LEFT JOIN room_assets a ON a.asset_id = e.asset_id
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        WHERE e.audit_id = ? ORDER BY e.id ASC
        """,
        (audit_id,),
    ).fetchall()
    result_entries = []
    for entry in entries:
        # Catalog rows remain linked for opening current details; snapshot values keep the
        # audit readable even if a catalog record is removed in a future workflow.
        asset = {
            "asset_id": str(entry["asset_id"]),
            "name": str(entry["catalog_name"] or entry["asset_name"]),
            "asset_type": str(entry["catalog_asset_type"] or entry["asset_type"]),
            "serial_number": str(entry["catalog_serial_number"] or entry["serial_number"]),
            "assigned_room_id": int(entry["assigned_room_id"])
            if entry["assigned_room_id"] is not None
            else None,
            "assigned_room_code": str(entry["assigned_room_code"])
            if entry["assigned_room_code"] is not None
            else None,
            "assigned_room_name": str(entry["assigned_room_name"])
            if entry["assigned_room_name"] is not None
            else None,
        }
        result_entries.append(
            {
                "id": int(entry["id"]),
                "asset_id": str(entry["asset_id"]),
                "expected_room_id": int(entry["expected_room_id"])
                if entry["expected_room_id"] is not None
                else None,
                "status": str(entry["status"]),
                "observation": str(entry["observation"]),
                "asset": asset,
                "asset_url": f"/api/assets/{entry['asset_id']}",
            }
        )
    return {
        "id": int(audit["id"]),
        "room_id": int(audit["room_id"]),
        "room_code": str(audit["room_code"]),
        "room_name": str(audit["room_name"]),
        "status": str(audit["status"]),
        "created_at": str(audit["created_at"]),
        "updated_at": str(audit["updated_at"]),
        "completed_at": audit["completed_at"],
        "counts": _counts(conn, audit_id, int(audit["room_id"])),
        "entries": result_entries,
    }


def _audit_summary(conn: sqlite3.Connection, audit: sqlite3.Row) -> dict:
    return {
        "id": int(audit["id"]),
        "room_id": int(audit["room_id"]),
        "room_code": str(audit["room_code"]),
        "room_name": str(audit["room_name"]),
        "status": str(audit["status"]),
        "created_at": str(audit["created_at"]),
        "updated_at": str(audit["updated_at"]),
        "completed_at": audit["completed_at"],
        "counts": _counts(conn, int(audit["id"]), int(audit["room_id"])),
    }


def register_room_audit_routes(app, get_db, auth) -> None:
    DbConn = Annotated[sqlite3.Connection, Depends(get_db)]

    @app.get("/api/assets", tags=["Assets"])
    def list_assets(
        conn: DbConn,
        q: Annotated[str, Query(max_length=120)] = "",
        asset_id: Annotated[str | None, Query(alias="id", max_length=100)] = None,
        room_id: Annotated[int | None, Query(gt=0)] = None,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if asset_id:
            clauses.append("a.asset_id = ?")
            params.append(asset_id.strip())
        if q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(a.asset_id LIKE ? OR a.name LIKE ? OR a.asset_type LIKE ? OR a.serial_number LIKE ?)")
            params.extend([like] * 4)
        if room_id is not None:
            clauses.append("a.assigned_room_id = ?")
            params.append(room_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(_asset_select() + f" {where} ORDER BY a.asset_id LIMIT 500", params).fetchall()
        return [_asset_dict(row) for row in rows]

    @app.get("/api/assets/{asset_id:path}", tags=["Assets"])
    def get_asset(
        asset_id: str,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict:
        row = conn.execute(_asset_select() + " WHERE a.asset_id = ?", (asset_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Asset {asset_id} not found.")
        return _asset_dict(row)

    @app.get("/assets/{asset_id:path}", tags=["Assets"], response_class=HTMLResponse)
    def asset_detail_page(
        asset_id: str,
        conn: DbConn,
        inventory_id: int | None = None,
        saved: str | None = None,
        _principal=Depends(
            auth.require_roles("admin", "manager", "requester", "auditor", login_redirect=True)
        ),
    ) -> HTMLResponse:
        row = conn.execute(_asset_select() + " WHERE a.asset_id = ?", (asset_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Asset {asset_id} not found.")
        asset = _asset_dict(row)
        values = {key: html.escape(str(value or "")) for key, value in asset.items()}
        can_submit_repair = _principal.role in {"admin", "manager", "requester"}
        loan_columns = {
            str(column["name"])
            for column in conn.execute("PRAGMA table_info(equipment_loans)").fetchall()
        }
        handled_by_column = "handled_by" if "handled_by" in loan_columns else "''"
        return_handled_by_column = (
            "return_handled_by" if "return_handled_by" in loan_columns else "''"
        )
        loan_history = conn.execute(
            f"""
            SELECT id, borrower, {handled_by_column} AS handled_by,
                   checked_out_at, due_date, handoff_note, returned_at,
                   return_note, {return_handled_by_column} AS return_handled_by
            FROM equipment_loans
            WHERE asset_id = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (asset_id,),
        ).fetchall()
        current_loan = next(
            (
                loan
                for loan in loan_history
                if loan["returned_at"] is None
                and int(loan["id"]) == asset["current_loan_id"]
            ),
            None,
        )
        location = " · ".join(filter(None, (asset["assigned_room_code"], asset["assigned_room_name"])))
        values["location"] = html.escape(location or "未分配")
        condition_labels = {
            "normal": "正常使用",
            "observing": "观察使用",
            "unavailable": "暂不可用",
            "assessment_required": "待评估",
        }
        values["condition_status"] = condition_labels.get(
            str(asset.get("condition_status", "normal")), "未知"
        )
        maintenance_orders = conn.execute(
            "SELECT * FROM maintenance_orders WHERE asset_id = ? ORDER BY id DESC",
            (asset_id,),
        ).fetchall()
        repair_status_labels = {
            "pending": "待处理",
            "in_progress": "处理中",
            "completed": "已完成",
        }
        repair_cards = []
        for order in maintenance_orders:
            photos = conn.execute(
                "SELECT id, file_name FROM maintenance_order_photos WHERE order_id = ? ORDER BY id",
                (order["id"],),
            ).fetchall()
            photo_links = " ".join(
                f'<a href="/api/maintenance-orders/photos/{int(photo["id"])}" target="_blank" rel="noopener">{html.escape(str(photo["file_name"]))}</a>'
                for photo in photos
            )
            records = conn.execute(
                "SELECT actor, action, note, created_at FROM maintenance_order_records WHERE order_id = ? ORDER BY id",
                (order["id"],),
            ).fetchall()
            record_list = "".join(
                f"<li><strong>{html.escape(str(record['action']))}</strong> · {html.escape(str(record['actor']))} · {html.escape(str(record['created_at']))}<br>{html.escape(str(record['note']))}</li>"
                for record in records
            )
            cost = (
                "—"
                if order["actual_cost_cents"] is None
                else f"¥{int(order['actual_cost_cents']) / 100:.2f}"
            )
            completed_status = condition_labels.get(
                str(order["completed_asset_status"] or ""), "—"
            )
            repair_cards.append(
                f"""<article class="repair-record">
<h3>{html.escape(str(order['order_no']))} · {repair_status_labels.get(str(order['status']), '未知')}</h3>
<p>{html.escape(str(order['description']))}</p>
<p>发现于 {html.escape(str(order['discovered_at']))} · 处理人 {html.escape(str(order['assignee']))}</p>
<p>实际费用 {cost} · 结单设备状态 {completed_status}</p>
<ul>{record_list}</ul><p>{photo_links}</p></article>"""
            )
        repair_history = "".join(repair_cards) or '<p>暂无维修记录。</p>'
        repair_submit_link = (
            '<a class="maintenance-link" href="#repair-request-form">提交报修</a>'
            if can_submit_repair
            else ""
        )
        latest_movement = asset["latest_movement"]
        if latest_movement:
            source_location = " · ".join(
                part
                for part in (
                    latest_movement["source_room_code"],
                    latest_movement["source_room_name"],
                )
                if part
            )
            target_location = " · ".join(
                part
                for part in (
                    latest_movement["target_room_code"],
                    latest_movement["target_room_name"],
                )
                if part
            )
            movement_history = f"""<section class="movement-history">
<h2>最近位置变更</h2>
<dl class="movement-details">
<dt>搬迁时间</dt><dd>{html.escape(latest_movement['moved_at'])}</dd>
<dt>原房间</dt><dd>{html.escape(source_location or '—')}</dd>
<dt>目标房间</dt><dd>{html.escape(target_location or '—')}</dd>
</dl></section>"""
        else:
            movement_history = (
                '<section class="movement-history"><h2>最近位置变更</h2>'
                "<p>暂无搬迁记录。</p></section>"
            )
        repair_submission_form = (
            f"""<section class="repair-request">
<h2>提交报修</h2>
<form id="repair-request-form" data-asset-id="{values['asset_id']}">
<label for="repair-description">故障描述</label>
<textarea id="repair-description" name="description" maxlength="2000" required placeholder="请描述设备故障、发生时间或异常现象"></textarea>
<div class="actions"><button type="submit">提交报修</button></div>
<p id="repair-request-result" role="status" aria-live="polite"></p>
</form>
</section>"""
            if can_submit_repair
            else ""
        )
        maintenance_url = f"/?maintenance_asset_id={quote(asset_id, safe='')}"
        print_label_url = html.escape(f"/?{urlencode({'print_asset': asset['asset_id']})}", quote=True)
        if asset["current_holder"]:
            if asset["due_status"] == "overdue":
                values["availability"] = "逾期"
            elif asset["due_status"] == "upcoming":
                values["availability"] = "即将到期"
            else:
                values["availability"] = "借出中"
            values["checkout"] = (
                f"<dt>当前借用人</dt><dd>{values['current_holder']}</dd>"
                f"<dt>借出经办人</dt><dd>{html.escape(str(current_loan['handled_by'] or '—')) if current_loan else '—'}</dd>"
                f"<dt>应归还日期</dt><dd>{values['checkout_due_date']}</dd>"
                f"<dt>借出备注</dt><dd>{html.escape(str(current_loan['handoff_note'] or '—')) if current_loan else '—'}</dd>"
                f"<dt>借用记录</dt><dd><a href=\"/api/equipment-checkout/loans/{values['current_loan_id']}/receipt.html\">查看借用记录</a></dd>"
            )
        else:
            values["availability"] = "可借用"
            values["checkout"] = ""
        if loan_history:
            history_records = []
            for loan in loan_history:
                returned_at = loan["returned_at"]
                history_records.append(
                    f"""<article class="loan-record">
<h3>{'当前借用' if returned_at is None else '借用记录'}</h3>
<dl class="loan-details">
<dt>借用人</dt><dd>{html.escape(str(loan['borrower'] or '—'))}</dd>
<dt>借出经办人</dt><dd>{html.escape(str(loan['handled_by'] or '—'))}</dd>
<dt>借出时间</dt><dd>{html.escape(str(loan['checked_out_at'] or '—'))}</dd>
<dt>预计归还日</dt><dd>{html.escape(str(loan['due_date'] or '—'))}</dd>
<dt>实际归还时间</dt><dd>{html.escape(str(returned_at or '未归还'))}</dd>
<dt>归还经办人</dt><dd>{html.escape(str(loan['return_handled_by'] or '—'))}</dd>
<dt>借出备注</dt><dd>{html.escape(str(loan['handoff_note'] or '—'))}</dd>
<dt>归还备注</dt><dd>{html.escape(str(loan['return_note'] or '—'))}</dd>
</dl></article>"""
                )
            loan_history_html = (
                '<section class="loan-history"><h2>借还记录</h2>'
                + "".join(history_records)
                + "</section>"
            )
        else:
            loan_history_html = (
                '<section class="loan-history"><h2>借还记录</h2>'
                '<p>暂无借还记录。</p></section>'
            )
        checkout_actions = ""
        if _principal.role in {"admin", "manager", "requester"}:
            today = datetime.now(UTC).date()
            handler = html.escape(_principal.username, quote=True)
            if current_loan is None:
                default_due_date = (today + timedelta(days=7)).isoformat()
                checkout_actions = f"""<section class="equipment-checkout-actions">
<h2>登记借用</h2>
<form id="equipment-checkout-form" data-asset-id="{values['asset_id']}">
<label for="checkout-borrower">借用人</label><input id="checkout-borrower" name="borrower" maxlength="120" required>
<label for="checkout-handler">借出经办人</label><input id="checkout-handler" name="handled_by" value="{handler}" maxlength="120" required>
<label for="checkout-due-date">预计归还日期</label><input id="checkout-due-date" name="due_date" type="date" min="{today.isoformat()}" value="{default_due_date}" required>
<label for="checkout-note">借出备注</label><textarea id="checkout-note" name="handoff_note" maxlength="1000"></textarea>
<div class="actions"><button type="submit">确认借出</button></div>
<p id="equipment-checkout-result" role="status" aria-live="polite"></p>
</form>
</section>"""
            else:
                checkout_actions = f"""<section class="equipment-checkout-actions">
<h2>登记归还</h2>
<form id="equipment-return-form" data-loan-id="{int(current_loan['id'])}">
<label for="return-handler">归还经办人</label><input id="return-handler" name="handled_by" value="{handler}" maxlength="120" required>
<label for="return-note">归还备注</label><textarea id="return-note" name="return_note" maxlength="1000"></textarea>
<div class="actions"><button type="submit">确认归还</button></div>
<p id="equipment-return-result" role="status" aria-live="polite"></p>
</form>
</section>"""
        room_options = conn.execute(
            "SELECT id, room_code, room_name FROM rooms ORDER BY room_code"
        ).fetchall()
        observed_options = ['<option value="">仅记录为已找到时可留空</option>'] + [
            f'<option value="{int(room["id"])}">{html.escape(str(room["room_code"]))} · {html.escape(str(room["room_name"]))}</option>'
            for room in room_options
        ]
        active_inventories = conn.execute(
            """
            SELECT i.id, i.scope_type, r.room_code, r.room_name,
                   f.floor_label, b.code AS building_code
            FROM room_inventories i
            LEFT JOIN rooms r ON r.id = i.room_id
            LEFT JOIN floors f ON f.id = COALESCE(i.floor_id, r.floor_id)
            LEFT JOIN buildings b ON b.id = f.building_id
            WHERE i.status = 'in_progress'
            ORDER BY i.updated_at DESC, i.id DESC
            """
        ).fetchall()
        options = []
        for active in active_inventories:
            label = (
                f"{active['room_code']} · {active['room_name']}"
                if active["scope_type"] == "room"
                else " · ".join(
                    str(part)
                    for part in (active["building_code"], active["floor_label"])
                    if part
                )
            )
            selected = " selected" if inventory_id == int(active["id"]) else ""
            options.append(
                f'<option value="{int(active["id"])}"{selected}>{html.escape(label)}</option>'
            )
        saved_message = {
            "found": "资产已记录为“已找到”。",
            "location_mismatch": "资产已记录为“位置不符”。",
        }.get(saved or "", "")
        inventory_action = (
            f"""<section class="inventory">
<h2>加入当前盘点</h2>
<form method="post" action="/room-inventories/from-label">
<input type="hidden" name="asset_id" value="{values['asset_id']}">
<label for="inventory">选择进行中的盘点</label>
<select id="inventory" name="inventory_id">{''.join(options)}</select>
<label for="observed-room">实际所在房间（位置不符时必填）</label>
<select id="observed-room" name="observed_room_id">{''.join(observed_options)}</select>
<div class="actions"><button type="submit" name="status" value="found">记录为已找到</button>
<button type="submit" name="status" value="location_mismatch" class="secondary">记录为位置不符</button></div>
<p id="inventory-result" role="status">{saved_message}</p>
</form>
</section>"""
            if active_inventories
            else '<section class="inventory"><h2>加入当前盘点</h2><p>当前没有进行中的盘点，请先从空间详情创建盘点。</p></section>'
        )
        page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>资产详情 · {values['asset_id']}</title><link rel="icon" href="data:,">
<style>
body {{ margin: 0; padding: 24px 16px; color: #172033; background: #f8fafc; font: 16px/1.5 system-ui, sans-serif; }}
main {{ max-width: 620px; margin: 0 auto; padding: 22px; border: 1px solid #dbe3ee; border-radius: 12px; background: #fff; }}
p {{ margin: 5px 0 0; color: #64748b; }}
dl {{ display: grid; grid-template-columns: 9rem 1fr; gap: 12px; margin: 24px 0 0; }}
dt {{ color: #64748b; }}
dd {{ margin: 0; overflow-wrap: anywhere; font-weight: 600; }}
a {{ color: #1d4ed8; }}
label {{ display: block; margin: 12px 0 6px; }}
select, button {{ min-height: 42px; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
select {{ width: 100%; background: white; }}
button {{ color: white; border-color: #1d4ed8; background: #1d4ed8; cursor: pointer; }}
button.secondary {{ color: #172033; border-color: #cbd5e1; background: white; }}
.inventory {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.inventory h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.movement-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.movement-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.movement-details {{ margin: 12px 0 0; grid-template-columns: 8rem 1fr; gap: 8px 12px; }}
.loan-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.loan-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.equipment-checkout-actions {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.equipment-checkout-actions h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.equipment-checkout-actions input, .equipment-checkout-actions textarea {{ width: 100%; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.equipment-checkout-actions textarea {{ min-height: 80px; }}
.equipment-checkout-actions p {{ min-height: 1.5em; margin-top: 8px; }}
.maintenance-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.maintenance-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.repair-request, .repair-request-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.repair-request h2, .repair-request-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.repair-request textarea {{ width: 100%; min-height: 110px; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.repair-request-record {{ margin-top: 12px; padding: 14px; border: 1px solid #dbe3ee; border-radius: 10px; }}
.repair-request-record h3 {{ margin: 0; font-size: 1rem; }}
.repair-request-record p {{ margin-top: 8px; }}
.repair-request-record .unfinished {{ color: #9a3412; font-weight: 600; }}
.loan-record {{ padding: 14px 0; border-top: 1px solid #e2e8f0; }}
.loan-record h3 {{ margin: 0; font-size: 1rem; }}
.loan-details {{ margin: 12px 0 0; grid-template-columns: 8rem 1fr; gap: 8px 12px; }}
.actions {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
#inventory-result {{ min-height: 1.5em; margin-top: 8px; }}
.print-label {{ display: inline-block; margin-top: 24px; margin-right: 12px; padding: 10px 14px; border-radius: 8px; color: #fff; background: #1d4ed8; text-decoration: none; font-weight: 600; }}
.repair-record {{ margin-top: 12px; padding: 14px; border: 1px solid #dbe3ee; border-radius: 10px; }}
.repair-record h3 {{ margin: 0; font-size: 1rem; }}
.repair-record ul {{ padding-left: 20px; }}
.repair-record li {{ margin-top: 8px; }}
.maintenance-link {{ display: inline-block; margin-top: 24px; margin-right: 12px; padding: 10px 14px; border-radius: 8px; color: #fff; background: #0f766e; text-decoration: none; font-weight: 600; }}
</style></head><body><main>
<a href="/">空间资产中枢</a><p>设备台账详情</p>
<h1>{values['name']}</h1>
<dl><dt>资产编号</dt><dd>{values['asset_id']}</dd>
<dt>类型</dt><dd>{values['asset_type']}</dd>
<dt>序列号</dt><dd>{values['serial_number'] or '—'}</dd>
<dt>当前归属</dt><dd>{values['location']}</dd>
<dt>设备状态</dt><dd>{values['condition_status']}</dd>
<dt>借用状态</dt><dd>{values['availability']}</dd>{values['checkout']}</dl>
<a class="print-label" href="{print_label_url}">打印二维码标签</a>
{repair_submit_link}
<a href="{maintenance_url}">打开维修看板</a>
<a href="/?equipment_asset_id={quote(asset['asset_id'], safe='')}">管理设备借还</a>
<a href="/?reservation_asset_id={quote(asset['asset_id'], safe='')}">查看预约日程</a>
{movement_history}
{checkout_actions}
{loan_history_html}
{repair_submission_form}
<section id="repair-request-history" class="repair-request-history" data-asset-id="{values['asset_id']}" aria-live="polite">
<h2>报修进度与历史记录</h2>
<p id="repair-request-loading">正在加载报修记录……</p>
<div id="repair-request-list"></div>
</section>
<section class="maintenance-history"><h2>维修记录</h2>{repair_history}</section>
{inventory_action}
</main><script>
(() => {{
  const form = document.getElementById("repair-request-form");
  const assetId = document.getElementById("repair-request-history").dataset.assetId;
  const loading = document.getElementById("repair-request-loading");
  const recordList = document.getElementById("repair-request-list");
  const statusLabels = {{ pending: "待处理", in_progress: "处理中", completed: "已完成" }};
  const checkoutForm = document.getElementById("equipment-checkout-form");
  const returnForm = document.getElementById("equipment-return-form");

  async function submitLoanAction(form, url, result) {{
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    result.textContent = "正在保存…";
    try {{
      const response = await fetch(url, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(Object.fromEntries(new FormData(form).entries())),
      }});
      if (!response.ok) {{
        const body = await response.json().catch(() => null);
        const detail = typeof body?.detail === "string" ? body.detail : body?.detail?.message;
        throw new Error(detail || "登记失败，请稍后重试。");
      }}
      result.textContent = "登记成功，正在更新资产状态和借还记录…";
      window.location.reload();
    }} catch (error) {{
      result.textContent = error.message || "登记失败，请稍后重试。";
      button.disabled = false;
    }}
  }}

  checkoutForm?.addEventListener("submit", (event) => {{
    event.preventDefault();
    const assetId = checkoutForm.dataset.assetId;
    const result = document.getElementById("equipment-checkout-result");
    void submitLoanAction(
      checkoutForm,
      `/api/equipment-checkout/assets/${{encodeURIComponent(assetId)}}/checkout`,
      result,
    );
  }});

  returnForm?.addEventListener("submit", (event) => {{
    event.preventDefault();
    const loanId = returnForm.dataset.loanId;
    const result = document.getElementById("equipment-return-result");
    void submitLoanAction(
      returnForm,
      `/api/equipment-checkout/loans/${{encodeURIComponent(loanId)}}/return`,
      result,
    );
  }});

  function addText(parent, tagName, text, className) {{
    const element = document.createElement(tagName);
    element.textContent = text;
    if (className) element.className = className;
    parent.appendChild(element);
    return element;
  }}

  function renderRequests(requests) {{
    recordList.replaceChildren();
    if (requests.length === 0) {{
      addText(recordList, "p", "暂无报修记录。");
      return;
    }}

    for (const request of requests) {{
      const article = document.createElement("article");
      article.className = "repair-request-record";
      const status = statusLabels[request.status] || "未知状态";
      addText(article, "h3", `报修 #${{request.id}} · ${{status}}`);
      if (request.status !== "completed") {{
        addText(article, "p", "此报修尚未完成。", "unfinished");
      }}
      addText(article, "p", `提交人 ${{request.submitted_by || "—"}} · ${{request.submitted_at || ""}}`);
      addText(article, "p", request.description || "");
      if (request.handler_note) addText(article, "p", `处理说明：${{request.handler_note}}`);

      if (request.records && request.records.length) {{
        const records = document.createElement("ul");
        for (const record of request.records) {{
          const recordStatus = statusLabels[record.status] || record.status || "";
          const entry = document.createElement("li");
          entry.textContent = [record.action, recordStatus, record.actor, record.created_at, record.note]
            .filter(Boolean).join(" · ");
          records.appendChild(entry);
        }}
        article.appendChild(records);
      }}
      recordList.appendChild(article);
    }}
  }}

  async function loadRequests() {{
    loading.textContent = "正在加载报修记录……";
    try {{
      const response = await fetch(`/api/assets/${{encodeURIComponent(assetId)}}/repair-requests`, {{
        credentials: "same-origin"
      }});
      if (!response.ok) throw new Error("加载报修记录失败，请刷新页面重试。");
      renderRequests(await response.json());
      loading.textContent = "";
    }} catch (error) {{
      loading.textContent = error.message || "加载报修记录失败，请刷新页面重试。";
    }}
  }}

  if (form) {{
    const description = document.getElementById("repair-description");
    const result = document.getElementById("repair-request-result");
    form.addEventListener("submit", async (event) => {{
      event.preventDefault();
      const button = form.querySelector("button[type=submit]");
      button.disabled = true;
      result.textContent = "正在提交……";
      try {{
        const response = await fetch("/api/repair-requests", {{
          method: "POST",
          credentials: "same-origin",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ asset_id: assetId, description: description.value.trim() }})
        }});
        if (!response.ok) {{
          const payload = await response.json().catch(() => ({{}}));
          throw new Error(payload.detail || "提交失败，请检查描述后重试。");
        }}
        description.value = "";
        result.textContent = "报修已提交，处理进度会显示在下方。";
        await loadRequests();
      }} catch (error) {{
        result.textContent = error.message || "提交失败，请稍后重试。";
      }} finally {{
        button.disabled = false;
      }}
    }});
  }}

  loadRequests();
}})();
</script></body></html>"""
        return HTMLResponse(page)

    @app.post("/api/room-audits", tags=["Room audits"])
    def create_room_audit(
        request: CreateAuditRequest,
        response: Response,
        conn: DbConn,
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        room = conn.execute("SELECT id FROM rooms WHERE id = ?", (request.room_id,)).fetchone()
        if room is None:
            raise HTTPException(404, f"Room {request.room_id} not found.")
        active = conn.execute(
            "SELECT id FROM room_audits WHERE room_id = ? AND status = 'in_progress'",
            (request.room_id,),
        ).fetchone()
        if active is not None:
            return _audit_detail(conn, int(active["id"]))

        now = _now()
        cursor = conn.execute(
            "INSERT INTO room_audits (room_id, status, created_at, updated_at) VALUES (?, 'in_progress', ?, ?)",
            (request.room_id, now, now),
        )
        audit_id = int(cursor.lastrowid)
        expected = conn.execute(
            "SELECT * FROM room_assets WHERE assigned_room_id = ? ORDER BY asset_id",
            (request.room_id,),
        ).fetchall()
        conn.executemany(
            """
            INSERT INTO room_audit_entries
                (audit_id, asset_id, expected_room_id, asset_name, asset_type, serial_number)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (audit_id, row["asset_id"], request.room_id, row["name"], row["asset_type"], row["serial_number"])
                for row in expected
            ],
        )
        response.status_code = 201
        return _audit_detail(conn, audit_id)

    @app.get("/api/room-audits", tags=["Room audits"])
    def list_room_audits(
        conn: DbConn,
        status: Annotated[Literal["all", "in_progress", "completed"], Query()] = "all",
    ) -> list[dict]:
        sql = """
            SELECT a.*, r.room_code, r.room_name FROM room_audits a
            JOIN rooms r ON r.id = a.room_id
        """
        if status == "all":
            rows = conn.execute(sql + " ORDER BY a.updated_at DESC, a.id DESC").fetchall()
        else:
            rows = conn.execute(
                sql + " WHERE a.status = ? ORDER BY a.updated_at DESC, a.id DESC", (status,)
            ).fetchall()
        return [_audit_summary(conn, row) for row in rows]

    @app.get("/api/room-audits/{audit_id}", tags=["Room audits"])
    def get_room_audit(audit_id: int, conn: DbConn) -> dict:
        return _audit_detail(conn, audit_id)

    @app.patch("/api/room-audits/{audit_id}/entries/{entry_id}", tags=["Room audits"])
    def update_room_audit_entry(
        audit_id: int,
        entry_id: int,
        request: UpdateAuditEntryRequest,
        conn: DbConn,
    ) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] != "in_progress":
            raise HTTPException(409, "A completed audit cannot be changed.")
        entry = conn.execute(
            "SELECT id, status FROM room_audit_entries WHERE id = ? AND audit_id = ?",
            (entry_id, audit_id),
        ).fetchone()
        if entry is None:
            raise HTTPException(404, f"Audit entry {entry_id} not found.")
        if entry["status"] == "unexpected":
            raise HTTPException(409, "Unexpected records can only be added through asset lookup.")
        conn.execute(
            "UPDATE room_audit_entries SET status = ?, observation = ? WHERE id = ?",
            (request.status, request.observation.strip(), entry_id),
        )
        conn.execute("UPDATE room_audits SET updated_at = ? WHERE id = ?", (_now(), audit_id))
        return _audit_detail(conn, audit_id)

    @app.post("/api/room-audits/{audit_id}/unexpected", tags=["Room audits"])
    def add_unexpected_asset(
        audit_id: int,
        request: UnexpectedAssetRequest,
        conn: DbConn,
    ) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] != "in_progress":
            raise HTTPException(409, "A completed audit cannot be changed.")
        asset_id = request.asset_id.strip()
        asset = conn.execute("SELECT * FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if asset is None:
            raise HTTPException(404, f"Asset {asset_id} not found in the catalog.")
        if asset["assigned_room_id"] == audit["room_id"]:
            raise HTTPException(409, "This asset is already on the expected list for this room.")
        try:
            conn.execute(
                """
                INSERT INTO room_audit_entries
                    (audit_id, asset_id, expected_room_id, asset_name, asset_type, serial_number, status, observation)
                VALUES (?, ?, ?, ?, ?, ?, 'unexpected', ?)
                """,
                (
                    audit_id,
                    asset_id,
                    asset["assigned_room_id"],
                    asset["name"],
                    asset["asset_type"],
                    asset["serial_number"],
                    request.observation.strip(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "This asset is already recorded in the audit.") from exc
        conn.execute("UPDATE room_audits SET updated_at = ? WHERE id = ?", (_now(), audit_id))
        return _audit_detail(conn, audit_id)

    @app.post("/api/room-audits/{audit_id}/complete", tags=["Room audits"])
    def complete_room_audit(audit_id: int, conn: DbConn) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] == "completed":
            return _audit_detail(conn, audit_id)
        counts = _counts(conn, audit_id, int(audit["room_id"]))
        if counts["pending"]:
            raise HTTPException(409, f"Mark all expected assets found or not found first ({counts['pending']} pending).")
        completed_at = _now()
        conn.execute(
            "UPDATE room_audits SET status = 'completed', updated_at = ?, completed_at = ? WHERE id = ?",
            (completed_at, completed_at, audit_id),
        )
        return _audit_detail(conn, audit_id)

    @app.get("/api/room-audits/{audit_id}/export.csv", tags=["Room audits"])
    def export_room_audit(audit_id: int, conn: DbConn) -> Response:
        audit = _get_audit(conn, audit_id)
        rows = conn.execute(
            """
            SELECT e.status, e.asset_id, e.asset_name, e.asset_type, e.serial_number,
                   e.expected_room_id, e.observation, r.room_code AS expected_room_code
            FROM room_audit_entries e
            LEFT JOIN rooms r ON r.id = e.expected_room_id
            WHERE e.audit_id = ? AND e.status IN ('not_found', 'unexpected')
            ORDER BY CASE e.status WHEN 'not_found' THEN 0 ELSE 1 END, e.asset_id
            """,
            (audit_id,),
        ).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("issue", "audited_room", "asset_id", "asset_name", "asset_type", "serial_number", "expected_room", "observation"))
        for row in rows:
            values = [
                "Not Found" if row["status"] == "not_found" else "Unexpected",
                audit["room_code"],
                row["asset_id"],
                row["asset_name"],
                row["asset_type"],
                row["serial_number"],
                row["expected_room_code"] or "Unassigned",
                row["observation"],
            ]
            writer.writerow([f"'{value}" if str(value).startswith(("=", "+", "-", "@")) else value for value in values])
        filename = f"room-audit-{audit_id}.csv"
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
