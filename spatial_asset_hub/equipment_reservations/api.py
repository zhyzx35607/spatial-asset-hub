"""单件设备预约：按资产维护开关、占用日程和个人预约。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.app.qr_auth import Principal

LOCAL_TIMEZONE = ZoneInfo("Asia/Shanghai")
BOOKING_ROLES = ("admin", "manager", "requester")


class ReservationRequest(BaseModel):
    starts_at: datetime
    ends_at: datetime
    purpose: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")


class ReservationSettingRequest(BaseModel):
    enabled: bool


def _now() -> datetime:
    return datetime.now(UTC)


def _time_key(value: datetime) -> str:
    """以固定宽度 UTC 格式保存，确保 SQLite 文本比较与时间先后相同。"""
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=LOCAL_TIMEZONE)
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _validate_interval(starts_at: datetime, ends_at: datetime) -> tuple[str, str]:
    start = _time_key(starts_at)
    end = _time_key(ends_at)
    if start >= end:
        raise HTTPException(422, "预约结束时间必须晚于开始时间。")
    if start <= _time_key(_now()):
        raise HTTPException(422, "预约开始时间必须晚于当前时间。")
    return start, end


def _asset_row(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row:
    row = conn.execute(
        """SELECT a.asset_id, a.name, a.asset_type, a.serial_number,
                  COALESCE(s.enabled, 0) AS reservation_enabled,
                  l.id AS current_loan_id, l.borrower AS current_holder,
                  l.due_date AS checkout_due_date
           FROM room_assets a
           LEFT JOIN equipment_reservation_settings s ON s.asset_id = a.asset_id
           LEFT JOIN equipment_loans l ON l.asset_id = a.asset_id AND l.returned_at IS NULL
           WHERE a.asset_id = ?""",
        (asset_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"设备 {asset_id} 不存在。")
    return row


def _asset_dict(row: sqlite3.Row) -> dict:
    return {
        "asset_id": str(row["asset_id"]),
        "name": str(row["name"]),
        "asset_type": str(row["asset_type"]),
        "serial_number": str(row["serial_number"]),
        "reservation_enabled": bool(row["reservation_enabled"]),
        # 借出状态单独返回，不会被预约状态覆盖。
        "checkout": {
            "status": "checked_out"
            if row["current_loan_id"] is not None
            else "available",
            "current_holder": row["current_holder"],
            "due_date": row["checkout_due_date"],
        },
    }


def _reservation_dict(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_name": str(row["asset_name"]),
        "username": str(row["username"]),
        "starts_at": str(row["starts_at"]),
        "ends_at": str(row["ends_at"]),
        "purpose": str(row["purpose"]),
        "created_at": str(row["created_at"]),
        "cancelled_at": row["cancelled_at"],
        "cancelled_by": row["cancelled_by"],
    }


def _reservation_select() -> str:
    return """SELECT r.*, a.name AS asset_name
              FROM equipment_reservations r
              JOIN room_assets a ON a.asset_id = r.asset_id"""


def _window_values(
    from_time: datetime | None, to_time: datetime | None
) -> tuple[str | None, str | None]:
    start = _time_key(from_time) if from_time is not None else None
    end = _time_key(to_time) if to_time is not None else None
    if start is not None and end is not None and start >= end:
        raise HTTPException(422, "查询结束时间必须晚于开始时间。")
    return start, end


def register_equipment_reservation_routes(app, get_db, auth) -> None:
    @app.get("/api/equipment-reservations/assets", tags=["设备预约"])
    def list_reservable_assets(
        _principal: Principal = Depends(auth.require_roles(*BOOKING_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        rows = conn.execute(
            """SELECT a.asset_id, a.name, a.asset_type, a.serial_number,
                      s.enabled AS reservation_enabled,
                      l.id AS current_loan_id, l.borrower AS current_holder,
                      l.due_date AS checkout_due_date
               FROM equipment_reservation_settings s
               JOIN room_assets a ON a.asset_id = s.asset_id
               LEFT JOIN equipment_loans l ON l.asset_id = a.asset_id AND l.returned_at IS NULL
               WHERE s.enabled = 1
               ORDER BY a.asset_id"""
        ).fetchall()
        return [_asset_dict(row) for row in rows]

    @app.put(
        "/api/equipment-reservations/assets/{asset_id}/settings", tags=["设备预约"]
    )
    def set_reservable(
        asset_id: str,
        request: ReservationSettingRequest,
        principal: Principal = Depends(auth.require_roles("admin", "manager")),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        _asset_row(conn, asset_id)
        now = _time_key(_now())
        conn.execute(
            """INSERT INTO equipment_reservation_settings
                   (asset_id, enabled, updated_by, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(asset_id) DO UPDATE SET enabled = excluded.enabled,
                   updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
            (asset_id, int(request.enabled), principal.username, now),
        )
        return {"asset_id": asset_id, "reservation_enabled": request.enabled}

    @app.get(
        "/api/equipment-reservations/assets/{asset_id}/schedule", tags=["设备预约"]
    )
    def get_schedule(
        asset_id: str,
        from_time: datetime | None = Query(default=None, alias="from"),
        to_time: datetime | None = Query(default=None, alias="to"),
        _principal: Principal = Depends(auth.require_roles(*BOOKING_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        asset = _asset_row(conn, asset_id)
        start, end = _window_values(from_time, to_time)
        clauses = ["r.asset_id = ?", "r.cancelled_at IS NULL"]
        params: list[str] = [asset_id]
        if end is not None:
            clauses.append("r.starts_at < ?")
            params.append(end)
        if start is not None:
            clauses.append("r.ends_at > ?")
            params.append(start)
        rows = conn.execute(
            _reservation_select()
            + " WHERE "
            + " AND ".join(clauses)
            + " ORDER BY r.starts_at, r.id",
            params,
        ).fetchall()
        return {
            "asset": _asset_dict(asset),
            "reservations": [_reservation_dict(row) for row in rows],
        }

    @app.post(
        "/api/equipment-reservations/assets/{asset_id}/reservations",
        tags=["设备预约"],
        status_code=201,
    )
    def create_reservation(
        asset_id: str,
        request: ReservationRequest,
        principal: Principal = Depends(auth.require_roles(*BOOKING_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        start, end = _validate_interval(request.starts_at, request.ends_at)
        conn.execute("BEGIN IMMEDIATE")
        asset = _asset_row(conn, asset_id)
        if not asset["reservation_enabled"]:
            raise HTTPException(409, "该设备尚未开放预约。")
        conflicts = conn.execute(
            _reservation_select()
            + " WHERE r.asset_id = ? AND r.cancelled_at IS NULL"
            + " AND r.starts_at < ? AND r.ends_at > ?"
            + " ORDER BY r.starts_at, r.id",
            (asset_id, end, start),
        ).fetchall()
        if conflicts:
            details = [_reservation_dict(row) for row in conflicts]
            raise HTTPException(
                409,
                detail={
                    "message": "所选时段已被预约，请选择其他时间。",
                    "asset_id": asset_id,
                    "conflicts": details,
                },
            )
        cursor = conn.execute(
            """INSERT INTO equipment_reservations
                   (asset_id, username, starts_at, ends_at, purpose, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                asset_id,
                principal.username,
                start,
                end,
                request.purpose.strip(),
                _time_key(_now()),
            ),
        )
        row = conn.execute(
            _reservation_select() + " WHERE r.id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _reservation_dict(row)

    @app.get("/api/equipment-reservations/my", tags=["设备预约"])
    def my_reservations(
        status: Literal["upcoming", "all", "cancelled"] = "upcoming",
        _principal: Principal = Depends(auth.require_roles(*BOOKING_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        clauses = ["r.username = ?"]
        params: list[str] = [_principal.username]
        if status == "cancelled":
            clauses.append("r.cancelled_at IS NOT NULL")
        else:
            clauses.append("r.cancelled_at IS NULL")
            if status == "upcoming":
                clauses.append("r.ends_at > ?")
                params.append(_time_key(_now()))
        rows = conn.execute(
            _reservation_select()
            + " WHERE "
            + " AND ".join(clauses)
            + " ORDER BY r.starts_at, r.id",
            params,
        ).fetchall()
        return [_reservation_dict(row) for row in rows]

    @app.delete("/api/equipment-reservations/{reservation_id}", tags=["设备预约"])
    def cancel_reservation(
        reservation_id: int,
        principal: Principal = Depends(auth.require_roles(*BOOKING_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM equipment_reservations WHERE id = ?", (reservation_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "预约记录不存在。")
        if row["username"] != principal.username and principal.role not in {
            "admin",
            "manager",
        }:
            raise HTTPException(403, "只能取消自己的预约。")
        if row["cancelled_at"] is not None:
            raise HTTPException(409, "该预约已经取消。")
        now = _time_key(_now())
        conn.execute(
            """UPDATE equipment_reservations SET cancelled_at = ?, cancelled_by = ?
               WHERE id = ?""",
            (now, principal.username, reservation_id),
        )
        updated = conn.execute(
            _reservation_select() + " WHERE r.id = ?", (reservation_id,)
        ).fetchone()
        return _reservation_dict(updated)

    @app.get("/api/equipment-reservations/admin/reservations", tags=["设备预约"])
    def list_all_reservations(
        status: Literal["active", "all", "cancelled"] = "active",
        asset_id: str | None = None,
        principal: Principal = Depends(auth.require_roles("admin", "manager")),
        conn=Depends(get_db),
    ) -> list[dict]:
        del principal
        clauses: list[str] = []
        params: list[str] = []
        if status == "cancelled":
            clauses.append("r.cancelled_at IS NOT NULL")
        elif status == "active":
            clauses.append("r.cancelled_at IS NULL")
        if asset_id:
            clauses.append("r.asset_id = ?")
            params.append(asset_id)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = conn.execute(
            _reservation_select() + where + " ORDER BY r.starts_at, r.asset_id, r.id",
            params,
        ).fetchall()
        return [_reservation_dict(row) for row in rows]
