"""Room and floor inventory API, backed by immutable expected-item snapshots."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, Form, HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, model_validator

from spatial_asset_hub.asset_files import attach_image_previews
from spatial_asset_hub.asset_models import attach_model_previews

InventoryStatus = Literal["pending", "found", "not_found", "location_mismatch"]
RoomInventoryFilter = Literal[
    "all", "available", "checked_out", "maintenance", "overdue", "upcoming"
]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class CreateInventoryRequest(BaseModel):
    room_id: int | None = Field(default=None, gt=0)
    floor_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def one_scope(self) -> CreateInventoryRequest:
        if (self.room_id is None) == (self.floor_id is None):
            raise ValueError("必须且只能选择一个房间或楼层。")
        return self


class UpdateEntryRequest(BaseModel):
    status: InventoryStatus
    observation: str = Field(default="", max_length=500)
    observed_room_id: int | None = Field(default=None, gt=0)


class AddAssetRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=100)
    status: Literal["found", "location_mismatch"] = "location_mismatch"
    observed_room_id: int | None = Field(default=None, gt=0)
    observation: str = Field(default="", max_length=500)


def _counts(conn: sqlite3.Connection, inventory_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT is_expected, status FROM room_inventory_entries WHERE inventory_id = ?",
        (inventory_id,),
    ).fetchall()
    expected = [row for row in rows if row["is_expected"]]
    pending = sum(row["status"] == "pending" for row in expected)
    return {
        "expected": len(expected),
        "found": sum(row["status"] == "found" for row in expected),
        "not_found": sum(row["status"] == "not_found" for row in expected),
        "pending": pending,
        "unverified": pending,
        "location_mismatch": sum(row["status"] == "location_mismatch" for row in rows),
    }


def _inventory_row(conn: sqlite3.Connection, inventory_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT i.*, r.room_code, r.room_name, f.floor_label,
               b.code AS building_code
        FROM room_inventories i
        LEFT JOIN rooms r ON r.id = i.room_id
        LEFT JOIN floors f ON f.id = COALESCE(i.floor_id, r.floor_id)
        LEFT JOIN buildings b ON b.id = f.building_id
        WHERE i.id = ?
        """,
        (inventory_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"盘点记录 {inventory_id} 不存在。")
    return row


def _scope_label(row: sqlite3.Row) -> str:
    if row["scope_type"] == "room":
        return f"{row['room_code']} · {row['room_name']}"
    return " · ".join(str(part) for part in (row["building_code"], row["floor_label"]) if part)


def _entry_query() -> str:
    return """
        SELECT e.*, a.assigned_room_id AS current_assigned_room_id,
               assigned.room_code AS current_assigned_room_code,
               assigned.room_name AS current_assigned_room_name,
               expected.room_code AS expected_room_code,
               expected.room_name AS expected_room_name,
               observed.room_code AS observed_room_code,
               observed.room_name AS observed_room_name
        FROM room_inventory_entries e
        LEFT JOIN room_assets a ON a.asset_id = e.asset_id
        LEFT JOIN rooms assigned ON assigned.id = a.assigned_room_id
        LEFT JOIN rooms expected ON expected.id = e.expected_room_id
        LEFT JOIN rooms observed ON observed.id = e.observed_room_id
    """


def _entry_out(row: sqlite3.Row) -> dict:
    asset = {
        "asset_id": str(row["asset_id"]),
        "name": str(row["asset_name"]),
        "asset_type": str(row["asset_type"]),
        "serial_number": str(row["serial_number"]),
        "assigned_room_id": int(row["expected_room_id"])
        if row["expected_room_id"] is not None
        else None,
        "assigned_room_code": row["expected_room_code"],
        "assigned_room_name": row["expected_room_name"],
    }
    return {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "expected_room_id": int(row["expected_room_id"])
        if row["expected_room_id"] is not None
        else None,
        "current_assigned_room_id": int(row["current_assigned_room_id"])
        if row["current_assigned_room_id"] is not None
        else None,
        "current_assigned_room_code": row["current_assigned_room_code"],
        "current_assigned_room_name": row["current_assigned_room_name"],
        "is_expected": bool(row["is_expected"]),
        "status": str(row["status"]),
        "observed_room_id": int(row["observed_room_id"])
        if row["observed_room_id"] is not None
        else None,
        "observed_room_code": row["observed_room_code"],
        "observed_room_name": row["observed_room_name"],
        "observation": str(row["observation"]),
        "asset": asset,
        "asset_url": f"/api/assets/{row['asset_id']}",
    }


def _detail(
    conn: sqlite3.Connection,
    inventory_id: int,
    status: str = "all",
    q: str = "",
) -> dict:
    inventory = _inventory_row(conn, inventory_id)
    clauses = ["e.inventory_id = ?"]
    params: list[object] = [inventory_id]
    if status != "all":
        clauses.append("e.status = ?")
        params.append(status)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(e.asset_id LIKE ? OR e.asset_name LIKE ? OR e.asset_type LIKE ? OR e.serial_number LIKE ?)")
        params.extend([like] * 4)
    entries = conn.execute(
        _entry_query() + f" WHERE {' AND '.join(clauses)} ORDER BY e.id ASC",
        params,
    ).fetchall()
    return {
        "id": int(inventory["id"]),
        "scope_type": str(inventory["scope_type"]),
        "room_id": int(inventory["room_id"]) if inventory["room_id"] is not None else None,
        "floor_id": int(inventory["floor_id"]) if inventory["floor_id"] is not None else None,
        "scope_label": _scope_label(inventory),
        "status": str(inventory["status"]),
        "created_at": str(inventory["created_at"]),
        "updated_at": str(inventory["updated_at"]),
        "completed_at": inventory["completed_at"],
        "counts": _counts(conn, inventory_id),
        "entries": [_entry_out(entry) for entry in entries],
    }


def _summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    result = {
        "id": int(row["id"]),
        "scope_type": str(row["scope_type"]),
        "room_id": int(row["room_id"]) if row["room_id"] is not None else None,
        "floor_id": int(row["floor_id"]) if row["floor_id"] is not None else None,
        "scope_label": _scope_label(row),
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "completed_at": row["completed_at"],
    }
    result["counts"] = _counts(conn, int(row["id"]))
    return result


def _require_room(conn: sqlite3.Connection, room_id: int) -> sqlite3.Row:
    room = conn.execute("SELECT id, floor_id FROM rooms WHERE id = ?", (room_id,)).fetchone()
    if room is None:
        raise HTTPException(404, f"房间 {room_id} 不存在。")
    return room


def _touch(conn: sqlite3.Connection, inventory_id: int) -> None:
    conn.execute(
        "UPDATE room_inventories SET updated_at = ? WHERE id = ?",
        (_now(), inventory_id),
    )


def register_room_inventory_routes(app, get_db) -> None:
    @app.post("/api/room-inventories", tags=["房间盘点"])
    def create_inventory(
        request: CreateInventoryRequest,
        response: Response,
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        if request.room_id is not None:
            _require_room(conn, request.room_id)
            scope_type, room_id, floor_id = "room", request.room_id, None
            active = conn.execute(
                "SELECT id FROM room_inventories WHERE scope_type = 'room' AND room_id = ? AND status = 'in_progress'",
                (room_id,),
            ).fetchone()
            expected = conn.execute(
                "SELECT * FROM room_assets WHERE assigned_room_id = ? ORDER BY asset_id",
                (room_id,),
            ).fetchall()
        else:
            floor_id = request.floor_id
            floor = conn.execute("SELECT id FROM floors WHERE id = ?", (floor_id,)).fetchone()
            if floor is None:
                raise HTTPException(404, f"楼层 {floor_id} 不存在。")
            scope_type, room_id = "floor", None
            active = conn.execute(
                "SELECT id FROM room_inventories WHERE scope_type = 'floor' AND floor_id = ? AND status = 'in_progress'",
                (floor_id,),
            ).fetchone()
            expected = conn.execute(
                """
                SELECT a.* FROM room_assets a JOIN rooms r ON r.id = a.assigned_room_id
                WHERE r.floor_id = ? ORDER BY a.asset_id
                """,
                (floor_id,),
            ).fetchall()
        if active is not None:
            return _detail(conn, int(active["id"]))

        now = _now()
        cursor = conn.execute(
            """
            INSERT INTO room_inventories (scope_type, room_id, floor_id, status, created_at, updated_at)
            VALUES (?, ?, ?, 'in_progress', ?, ?)
            """,
            (scope_type, room_id, floor_id, now, now),
        )
        inventory_id = int(cursor.lastrowid)
        conn.executemany(
            """
            INSERT INTO room_inventory_entries
                (inventory_id, asset_id, expected_room_id, asset_name, asset_type, serial_number)
            SELECT ?, ?, ?, ?, ?, ?
            """,
            [
                (
                    inventory_id,
                    row["asset_id"],
                    row["assigned_room_id"],
                    row["name"],
                    row["asset_type"],
                    row["serial_number"],
                )
                for row in expected
            ],
        )
        response.status_code = 201
        return _detail(conn, inventory_id)

    @app.get("/api/room-inventories", tags=["房间盘点"])
    def list_inventories(
        conn=Depends(get_db),
        status: Annotated[Literal["all", "in_progress", "completed"], Query()] = "all",
    ) -> list[dict]:
        sql = """
            SELECT i.*, r.room_code, r.room_name, f.floor_label, b.code AS building_code
            FROM room_inventories i
            LEFT JOIN rooms r ON r.id = i.room_id
            LEFT JOIN floors f ON f.id = COALESCE(i.floor_id, r.floor_id)
            LEFT JOIN buildings b ON b.id = f.building_id
        """
        if status == "all":
            rows = conn.execute(sql + " ORDER BY i.updated_at DESC, i.id DESC").fetchall()
        else:
            rows = conn.execute(
                sql + " WHERE i.status = ? ORDER BY i.updated_at DESC, i.id DESC", (status,)
            ).fetchall()
        return [_summary(conn, row) for row in rows]

    @app.get("/api/room-inventories/active", tags=["房间盘点"])
    def list_active_inventories(conn=Depends(get_db)) -> list[dict]:
        rows = conn.execute(
            """
            SELECT i.*, r.room_code, r.room_name, f.floor_label, b.code AS building_code
            FROM room_inventories i
            LEFT JOIN rooms r ON r.id = i.room_id
            LEFT JOIN floors f ON f.id = COALESCE(i.floor_id, r.floor_id)
            LEFT JOIN buildings b ON b.id = f.building_id
            WHERE i.status = 'in_progress'
            ORDER BY i.updated_at DESC, i.id DESC
            """
        ).fetchall()
        return [_summary(conn, row) for row in rows]

    @app.get("/api/room-inventories/{inventory_id}", tags=["房间盘点"])
    def get_inventory(
        inventory_id: int,
        conn=Depends(get_db),
        status: Annotated[Literal["all", "pending", "found", "not_found", "location_mismatch"], Query()] = "all",
        q: Annotated[str, Query(max_length=120)] = "",
    ) -> dict:
        return _detail(conn, inventory_id, status, q)

    @app.patch("/api/room-inventories/{inventory_id}/entries/{entry_id}", tags=["房间盘点"])
    def update_entry(
        inventory_id: int,
        entry_id: int,
        request: UpdateEntryRequest,
        conn=Depends(get_db),
    ) -> dict:
        inventory = _inventory_row(conn, inventory_id)
        if inventory["status"] != "in_progress":
            raise HTTPException(409, "已完成的盘点不能修改。")
        entry = conn.execute(
            "SELECT id, is_expected FROM room_inventory_entries WHERE id = ? AND inventory_id = ?",
            (entry_id, inventory_id),
        ).fetchone()
        if entry is None:
            raise HTTPException(404, f"盘点明细 {entry_id} 不存在。")
        if request.status == "pending" and not entry["is_expected"]:
            raise HTTPException(409, "额外登记的资产不能改回未盘状态。")
        if request.observed_room_id is not None:
            _require_room(conn, request.observed_room_id)
        observed_room_id = request.observed_room_id
        if request.status == "location_mismatch" and observed_room_id is None and inventory["scope_type"] == "room":
            observed_room_id = int(inventory["room_id"])
        conn.execute(
            """
            UPDATE room_inventory_entries
            SET status = ?, observation = ?, observed_room_id = ?
            WHERE id = ?
            """,
            (request.status, request.observation.strip(), observed_room_id, entry_id),
        )
        _touch(conn, inventory_id)
        return _detail(conn, inventory_id)

    @app.post("/api/room-inventories/{inventory_id}/assets", tags=["房间盘点"])
    def add_asset(
        inventory_id: int,
        request: AddAssetRequest,
        conn=Depends(get_db),
    ) -> dict:
        inventory = _inventory_row(conn, inventory_id)
        if inventory["status"] != "in_progress":
            raise HTTPException(409, "已完成的盘点不能修改。")
        asset_id = request.asset_id.strip()
        asset = conn.execute("SELECT * FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if asset is None:
            raise HTTPException(404, f"资产 {asset_id} 不存在。")
        if request.observed_room_id is not None:
            _require_room(conn, request.observed_room_id)
        observed_room_id = request.observed_room_id
        if observed_room_id is None and inventory["scope_type"] == "room":
            observed_room_id = int(inventory["room_id"])
        existing = conn.execute(
            "SELECT id FROM room_inventory_entries WHERE inventory_id = ? AND asset_id = ?",
            (inventory_id, asset_id),
        ).fetchone()
        if existing is not None:
            conn.execute(
                """
                UPDATE room_inventory_entries
                SET status = ?, observed_room_id = ?, observation = ?
                WHERE id = ?
                """,
                (request.status, observed_room_id, request.observation.strip(), int(existing["id"])),
            )
        else:
            conn.execute(
                """
                INSERT INTO room_inventory_entries
                    (inventory_id, asset_id, expected_room_id, asset_name, asset_type,
                     serial_number, is_expected, status, observed_room_id, observation)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    inventory_id,
                    asset_id,
                    asset["assigned_room_id"],
                    asset["name"],
                    asset["asset_type"],
                    asset["serial_number"],
                    request.status,
                    observed_room_id,
                    request.observation.strip(),
                ),
            )
        _touch(conn, inventory_id)
        return _detail(conn, inventory_id)

    @app.post("/room-inventories/from-label", tags=["房间盘点"])
    def add_asset_from_label(
        inventory_id: Annotated[int, Form(gt=0)],
        asset_id: Annotated[str, Form(min_length=1, max_length=100)],
        status: Annotated[Literal["found", "location_mismatch"], Form()],
        conn=Depends(get_db),
        observed_room_id: Annotated[int | None, Form(gt=0)] = None,
    ) -> RedirectResponse:
        add_asset(
            inventory_id,
            AddAssetRequest(
                asset_id=asset_id,
                status=status,
                observed_room_id=observed_room_id,
            ),
            conn,
        )
        return RedirectResponse(
            f"/assets/{quote(asset_id, safe='')}?inventory_id={inventory_id}&saved={status}",
            status_code=303,
        )

    @app.post("/api/room-inventories/{inventory_id}/complete", tags=["房间盘点"])
    def complete_inventory(inventory_id: int, conn=Depends(get_db)) -> dict:
        inventory = _inventory_row(conn, inventory_id)
        if inventory["status"] == "completed":
            return _detail(conn, inventory_id)
        pending = _counts(conn, inventory_id)["pending"]
        if pending:
            raise HTTPException(409, f"请先处理全部待盘资产（剩余 {pending} 项）。")
        now = _now()
        conn.execute(
            "UPDATE room_inventories SET status = 'completed', updated_at = ?, completed_at = ? WHERE id = ?",
            (now, now, inventory_id),
        )
        return _detail(conn, inventory_id)

    @app.get("/api/room-inventories/{inventory_id}/export.csv", tags=["房间盘点"])
    def export_inventory(inventory_id: int, conn=Depends(get_db)) -> Response:
        inventory = _inventory_row(conn, inventory_id)
        rows = conn.execute(
            """
            SELECT e.status, e.asset_id, e.asset_name, e.asset_type, e.serial_number,
                   e.expected_room_id, e.observed_room_id, e.observation,
                   expected.room_code AS expected_room_code,
                   observed.room_code AS observed_room_code
            FROM room_inventory_entries e
            LEFT JOIN rooms expected ON expected.id = e.expected_room_id
            LEFT JOIN rooms observed ON observed.id = e.observed_room_id
            WHERE e.inventory_id = ? AND e.status IN ('not_found', 'location_mismatch')
            ORDER BY CASE e.status WHEN 'not_found' THEN 0 ELSE 1 END, e.asset_id
            """,
            (inventory_id,),
        ).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("差异类型", "盘点范围", "资产编号", "资产名称", "资产类型", "序列号", "应在位置", "实际位置", "备注"))
        for row in rows:
            values = [
                "未找到" if row["status"] == "not_found" else "位置不符",
                _scope_label(inventory),
                row["asset_id"],
                row["asset_name"],
                row["asset_type"],
                row["serial_number"],
                row["expected_room_code"] or "未分配",
                row["observed_room_code"] or "未记录",
                row["observation"],
            ]
            writer.writerow([f"'{value}" if str(value).startswith(("=", "+", "-", "@")) else value for value in values])
        return Response(
            "\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="room-inventory-{inventory_id}.csv"'},
        )

    _register_live_room_inventory_routes(app, get_db)


def _room_assets(conn: sqlite3.Connection, room_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT a.asset_id, a.name, a.asset_type, a.serial_number,
               a.condition_status, a.assigned_room_id, a.tags,
               l.id AS current_loan_id, l.borrower AS current_holder,
               l.due_date AS checkout_due_date,
               (SELECT COUNT(*) FROM maintenance_history mh
                WHERE mh.asset_id = a.asset_id) AS repair_record_count,
               (SELECT MAX(mh.maintenance_date) FROM maintenance_history mh
                WHERE mh.asset_id = a.asset_id) AS latest_repair_date,
               m.id AS maintenance_order_id, m.status AS maintenance_status,
               r.room_code AS assigned_room_code, r.room_name AS assigned_room_name
        FROM room_assets a
        LEFT JOIN equipment_loans l
          ON l.asset_id = a.asset_id AND l.returned_at IS NULL
        LEFT JOIN maintenance_orders m ON m.id = (
            SELECT mo.id FROM maintenance_orders mo
            WHERE mo.asset_id = a.asset_id
            ORDER BY CASE WHEN mo.status IN ('pending', 'in_progress') THEN 0 ELSE 1 END,
                     mo.id DESC
            LIMIT 1
        )
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        WHERE a.assigned_room_id = ?
        ORDER BY a.asset_id
        """,
        (room_id,),
    ).fetchall()

    assets = []
    for row in rows:
        due_date = row["checkout_due_date"]
        due_status = "none"
        if due_date:
            due_day = date.fromisoformat(str(due_date)[:10])
            today = datetime.now(UTC).date()
            if due_day < today:
                due_status = "overdue"
            elif due_day <= today + timedelta(days=7):
                due_status = "upcoming"
        borrower = row["current_holder"]
        assets.append(
            {
                "asset_id": str(row["asset_id"]),
                "name": str(row["name"]),
                "asset_type": str(row["asset_type"]),
                "serial_number": str(row["serial_number"]),
                "condition_status": str(row["condition_status"]),
                "tags": _parse_asset_tags(row["tags"]),
                "availability": "checked_out"
                if row["current_loan_id"] is not None
                else "available",
                "due_status": due_status,
                "borrower": borrower,
                "current_holder": borrower,
                "checkout_due_date": due_date,
                "repair_record_count": int(row["repair_record_count"]),
                "latest_repair_date": row["latest_repair_date"],
                "maintenance_status": row["maintenance_status"],
                "maintenance_due_date": None,
                "maintenance_order_id": int(row["maintenance_order_id"])
                if row["maintenance_order_id"] is not None
                else None,
                "assigned_room_id": int(row["assigned_room_id"]),
                "assigned_room_code": row["assigned_room_code"],
                "assigned_room_name": row["assigned_room_name"],
                "asset_url": f"/assets/{quote(str(row['asset_id']), safe='')}",
            }
        )
    return assets


def _parse_asset_tags(raw_tags: object) -> list[str]:
    try:
        tags = json.loads(raw_tags or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(tags, list):
        return []

    normalized = []
    for raw_tag in tags:
        if isinstance(raw_tag, str):
            tag = raw_tag.strip()
            if tag and tag not in normalized:
                normalized.append(tag)
    return normalized


def _live_counts(assets: list[dict]) -> dict[str, int]:
    return {
        "total": len(assets),
        "available": sum(asset["availability"] == "available" for asset in assets),
        "checked_out": sum(asset["availability"] == "checked_out" for asset in assets),
        "overdue": sum(asset["due_status"] == "overdue" for asset in assets),
        "upcoming": sum(asset["due_status"] == "upcoming" for asset in assets),
        "maintenance": sum(
            asset["maintenance_status"] in {"pending", "in_progress"}
            or asset["condition_status"] != "normal"
            for asset in assets
        ),
        "unavailable": sum(asset["condition_status"] == "unavailable" for asset in assets),
    }


def _register_live_room_inventory_routes(app, get_db) -> None:
    @app.get("/api/rooms/{room_id}/inventory", tags=["房间设备清单"])
    def get_room_inventory(
        room_id: int,
        status: RoomInventoryFilter = "all",
        conn=Depends(get_db),
    ) -> dict:
        room = conn.execute(
            """SELECT r.id, r.room_code, r.room_name, r.room_type, r.usable_area_sqm,
                      f.floor_label, b.code AS building_code, b.name AS building_name
               FROM rooms r JOIN floors f ON f.id = r.floor_id
               JOIN buildings b ON b.id = f.building_id WHERE r.id = ?""",
            (room_id,),
        ).fetchone()
        if room is None:
            raise HTTPException(404, f"房间 {room_id} 不存在。")

        assets = _room_assets(conn, room_id)
        counts = _live_counts(assets)
        if status == "available":
            visible = [asset for asset in assets if asset["availability"] == "available"]
        elif status == "checked_out":
            visible = [asset for asset in assets if asset["availability"] == "checked_out"]
        elif status == "maintenance":
            visible = [
                asset
                for asset in assets
                if asset["maintenance_status"] in {"pending", "in_progress"}
                or asset["condition_status"] != "normal"
            ]
        elif status in {"overdue", "upcoming"}:
            visible = [asset for asset in assets if asset["due_status"] == status]
        else:
            visible = assets

        attach_model_previews(conn, visible)
        attach_image_previews(conn, visible)
        return {
            "room": {
                "id": int(room["id"]),
                "room_code": str(room["room_code"]),
                "room_name": str(room["room_name"]),
                "room_type": str(room["room_type"]),
                "usable_area_sqm": float(room["usable_area_sqm"]),
                "building_code": str(room["building_code"]),
                "building_name": str(room["building_name"]),
                "floor_label": str(room["floor_label"]),
            },
            "counts": counts,
            "status": status,
            "assets": visible,
        }
