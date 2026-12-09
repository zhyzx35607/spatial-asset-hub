"""设备报修提交、管理与历史进度接口。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app.qr_auth import Principal

REPAIR_ROLES = ("admin", "manager", "requester")
READ_REPAIR_ROLES = (*REPAIR_ROLES, "auditor")
MANAGER_ROLES = ("admin", "manager")
REPAIR_STATUSES = {"pending", "in_progress", "completed"}


class RepairRequestCreate(BaseModel):
    asset_id: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)


class RepairRequestUpdate(BaseModel):
    status: str
    note: str = Field(min_length=1, max_length=1000)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _validate_status(status: str) -> None:
    if status not in REPAIR_STATUSES:
        raise HTTPException(422, "报修状态只能是待处理、处理中或已完成。")


def _request_row(conn: sqlite3.Connection, request_id: int) -> sqlite3.Row:
    row = conn.execute(
        """SELECT q.*, a.name AS asset_name,
                  a.assigned_room_id AS room_id, r.room_code, r.room_name
           FROM repair_requests q
           JOIN room_assets a ON a.asset_id = q.asset_id
           LEFT JOIN rooms r ON r.id = a.assigned_room_id
           WHERE q.id = ?""",
        (request_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "报修记录不存在。")
    return row


def _request_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    records = conn.execute(
        """SELECT id, action, status, note, actor, created_at
           FROM repair_request_records WHERE request_id = ? ORDER BY id""",
        (int(row["id"]),),
    ).fetchall()
    return {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_name": str(row["asset_name"]),
        "description": str(row["description"]),
        "status": str(row["status"]),
        "handler_note": str(row["handler_note"]),
        "submitted_by": str(row["submitted_by"]),
        "submitted_at": str(row["submitted_at"]),
        "updated_at": str(row["updated_at"]),
        "handled_by": row["handled_by"],
        "handled_at": row["handled_at"],
        "room_id": int(row["room_id"]) if row["room_id"] is not None else None,
        "submitted_room_id": row["submitted_room_id"],
        "room_code": row["room_code"],
        "room_name": row["room_name"],
        "records": [
            {
                "id": int(record["id"]),
                "action": str(record["action"]),
                "status": str(record["status"]),
                "note": str(record["note"]),
                "actor": str(record["actor"]),
                "created_at": str(record["created_at"]),
            }
            for record in records
        ],
    }


def register_repair_request_routes(app, get_db, auth) -> None:
    @app.post(
        "/api/repair-requests",
        tags=["设备报修"],
        status_code=201,
    )
    def create_repair_request(
        request: RepairRequestCreate,
        principal: Principal = Depends(auth.require_roles(*REPAIR_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        asset_id = request.asset_id.strip()
        description = request.description.strip()
        if not asset_id:
            raise HTTPException(422, "请选择设备。")
        if not description:
            raise HTTPException(422, "请填写故障描述。")

        conn.execute("BEGIN IMMEDIATE")
        asset = conn.execute(
            "SELECT asset_id, assigned_room_id FROM room_assets WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "设备不存在。")

        submitted_at = _now()
        cursor = conn.execute(
            """INSERT INTO repair_requests
                   (asset_id, submitted_room_id, description, status, submitted_by,
                    submitted_at, updated_at)
               VALUES (?, ?, ?, 'pending', ?, ?, ?)""",
            (
                asset_id,
                asset["assigned_room_id"],
                description,
                principal.username,
                submitted_at,
                submitted_at,
            ),
        )
        request_id = int(cursor.lastrowid)
        conn.execute(
            """INSERT INTO repair_request_records
                   (request_id, action, status, actor, created_at)
               VALUES (?, '提交报修', 'pending', ?, ?)""",
            (request_id, principal.username, submitted_at),
        )
        result = _request_dict(conn, _request_row(conn, request_id))
        conn.commit()
        return result

    @app.get(
        "/api/assets/{asset_id:path}/repair-requests",
        tags=["设备报修"],
    )
    def list_asset_repair_requests(
        asset_id: str,
        principal: Principal = Depends(auth.require_roles(*READ_REPAIR_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        asset = conn.execute(
            "SELECT asset_id FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "设备不存在。")
        submitter_filter = " AND q.submitted_by = ?" if principal.role == "requester" else ""
        params = (asset_id, principal.username) if submitter_filter else (asset_id,)
        rows = conn.execute(
            f"""SELECT q.id FROM repair_requests q
                WHERE q.asset_id = ?{submitter_filter}
                ORDER BY q.submitted_at DESC, q.id DESC""",
            params,
        ).fetchall()
        return [
            _request_dict(conn, _request_row(conn, int(row["id"]))) for row in rows
        ]

    @app.get("/api/repair-requests", tags=["设备报修"])
    def list_repair_requests(
        room_id: int | None = Query(default=None),
        status: str | None = Query(default=None),
        _principal: Principal = Depends(auth.require_roles(*MANAGER_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        if status is not None:
            _validate_status(status)
        clauses: list[str] = []
        params: list[str | int] = []
        if room_id is not None:
            clauses.append("a.assigned_room_id = ?")
            params.append(room_id)
        if status is not None:
            clauses.append("q.status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""SELECT q.id FROM repair_requests q
                JOIN room_assets a ON a.asset_id = q.asset_id
                {where}
                ORDER BY CASE q.status
                    WHEN 'pending' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END,
                    q.submitted_at, q.id""",
            params,
        ).fetchall()
        return [
            _request_dict(conn, _request_row(conn, int(row["id"]))) for row in rows
        ]

    @app.patch("/api/repair-requests/{request_id}", tags=["设备报修"])
    def update_repair_request(
        request_id: int,
        request: RepairRequestUpdate,
        principal: Principal = Depends(auth.require_roles(*MANAGER_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        _validate_status(request.status)
        note = request.note.strip()
        if not note:
            raise HTTPException(422, "请填写处理说明。")

        conn.execute("BEGIN IMMEDIATE")
        _request_row(conn, request_id)
        handled_at = _now()
        conn.execute(
            """UPDATE repair_requests
               SET status = ?, handler_note = ?, handled_by = ?, handled_at = ?,
                   updated_at = ?
               WHERE id = ?""",
            (
                request.status,
                note,
                principal.username,
                handled_at,
                handled_at,
                request_id,
            ),
        )
        conn.execute(
            """INSERT INTO repair_request_records
                   (request_id, action, status, note, actor, created_at)
               VALUES (?, '更新处理进度', ?, ?, ?, ?)""",
            (request_id, request.status, note, principal.username, handled_at),
        )
        result = _request_dict(conn, _request_row(conn, request_id))
        conn.commit()
        return result
