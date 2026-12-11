"""设备详情页使用的维修历史时间线接口。"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.qr_auth import Principal

READ_ROLES = ("admin", "manager", "requester", "auditor")
WRITE_ROLES = ("admin", "manager")
_CENT = Decimal("0.01")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _normalise_date(value: object) -> object:
    """Allow a date picker value and an ISO datetime value alike."""
    if isinstance(value, str) and "T" in value:
        return value.split("T", 1)[0]
    return value


def _money_to_cents(value: Decimal | float | int | str) -> int:
    try:
        amount = Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(status_code=422, detail="费用必须是非负金额。") from exc
    if amount < 0 or amount > Decimal("9999999999.99"):
        raise HTTPException(status_code=422, detail="费用必须是 0 至 9999999999.99 元。")
    return int(amount * 100)


def _cost_display(cents: int) -> str:
    return f"¥{cents / 100:.2f}"


class MaintenanceHistoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fault_description: str = Field(min_length=1, max_length=2000)
    maintenance_type: Literal["repair", "inspection", "replacement"] = "repair"
    maintenance_date: date
    handled_by: str = Field(default="", max_length=200)
    resolution: str = Field(min_length=1, max_length=4000)
    cost: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="before")
    @classmethod
    def accept_iso_datetime(cls, values: object) -> object:
        if isinstance(values, dict) and "maintenance_date" in values:
            values = dict(values)
            values["maintenance_date"] = _normalise_date(values["maintenance_date"])
        return values


class MaintenanceHistoryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fault_description: str | None = Field(default=None, min_length=1, max_length=2000)
    maintenance_type: Literal["repair", "inspection", "replacement"] | None = None
    maintenance_date: date | None = None
    handled_by: str | None = Field(default=None, min_length=1, max_length=200)
    resolution: str | None = Field(default=None, min_length=1, max_length=4000)
    cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="before")
    @classmethod
    def accept_iso_datetime(cls, values: object) -> object:
        if isinstance(values, dict):
            values = dict(values)
            for field_name in (
                "fault_description", "maintenance_type", "maintenance_date",
                "handled_by", "resolution", "cost",
            ):
                if field_name in values and values[field_name] is None:
                    raise ValueError("更新字段不能为 null。")
            if "maintenance_date" in values:
                values["maintenance_date"] = _normalise_date(values["maintenance_date"])
        return values


def _asset(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT asset_id, name FROM room_assets WHERE asset_id = ?", (asset_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="设备不存在。")
    return row


def _history_row(conn: sqlite3.Connection, asset_id: str, record_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT h.*, a.name AS asset_name
        FROM maintenance_history h
        JOIN room_assets a ON a.asset_id = h.asset_id
        WHERE h.id = ? AND h.asset_id = ?
        """,
        (record_id, asset_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="维修记录不存在。")
    return row


def _history_dict(row: sqlite3.Row) -> dict:
    cents = int(row["cost_cents"])
    return {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_name": str(row["asset_name"]),
        "fault_description": str(row["fault_description"]),
        "maintenance_type": str(row["maintenance_type"]),
        "maintenance_date": str(row["maintenance_date"]),
        "handled_by": str(row["handled_by"]),
        "resolution": str(row["resolution"]),
        "cost": cents / 100,
        "cost_cents": cents,
        "cost_display": _cost_display(cents),
        "created_by": str(row["created_by"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def register_maintenance_history_routes(app, get_db, auth) -> None:
    """Register the authenticated asset repair timeline endpoints."""

    @app.get(
        "/api/assets/{asset_id:path}/maintenance-history",
        tags=["设备维修历史"],
    )
    def list_history(
        asset_id: str,
        maintenance_type: Literal["repair", "inspection", "replacement"] | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        conn: sqlite3.Connection = Depends(get_db),
        _principal: Principal = Depends(auth.require_roles(*READ_ROLES)),
    ) -> list[dict]:
        _asset(conn, asset_id)
        if start_date and end_date and start_date > end_date:
            raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期。")
        filters = ["h.asset_id = ?"]
        values: list[object] = [asset_id]
        if maintenance_type is not None:
            filters.append("h.maintenance_type = ?")
            values.append(maintenance_type)
        if start_date is not None:
            filters.append("h.maintenance_date >= ?")
            values.append(start_date.isoformat())
        if end_date is not None:
            filters.append("h.maintenance_date <= ?")
            values.append(end_date.isoformat())
        rows = conn.execute(
            f"""
            SELECT h.*, a.name AS asset_name
            FROM maintenance_history h
            JOIN room_assets a ON a.asset_id = h.asset_id
            WHERE {' AND '.join(filters)}
            ORDER BY h.maintenance_date DESC, h.id DESC
            """,
            values,
        ).fetchall()
        return [_history_dict(row) for row in rows]

    @app.post(
        "/api/assets/{asset_id:path}/maintenance-history",
        tags=["设备维修历史"],
        status_code=201,
    )
    def create_history(
        asset_id: str,
        request: MaintenanceHistoryCreate,
        conn: sqlite3.Connection = Depends(get_db),
        principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
    ) -> dict:
        _asset(conn, asset_id)
        fault = request.fault_description.strip()
        resolution = request.resolution.strip()
        if not fault:
            raise HTTPException(status_code=422, detail="请填写故障描述。")
        if not resolution:
            raise HTTPException(status_code=422, detail="请填写处理内容。")
        now = _now()
        cursor = conn.execute(
            """
            INSERT INTO maintenance_history
                (asset_id, fault_description, maintenance_type, maintenance_date,
                 handled_by, resolution,
                 cost_cents, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                fault,
                request.maintenance_type,
                request.maintenance_date.isoformat(),
                request.handled_by.strip() or principal.username,
                resolution,
                _money_to_cents(request.cost),
                principal.username,
                now,
                now,
            ),
        )
        return _history_dict(conn.execute(
            """
            SELECT h.*, a.name AS asset_name FROM maintenance_history h
            JOIN room_assets a ON a.asset_id = h.asset_id WHERE h.id = ?
            """,
            (int(cursor.lastrowid),),
        ).fetchone())

    @app.patch(
        "/api/assets/{asset_id:path}/maintenance-history/{record_id}",
        tags=["设备维修历史"],
    )
    def update_history(
        asset_id: str,
        record_id: int,
        request: MaintenanceHistoryPatch,
        conn: sqlite3.Connection = Depends(get_db),
        _principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
    ) -> dict:
        _asset(conn, asset_id)
        _history_row(conn, asset_id, record_id)
        changes = request.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="请至少填写一项要更新的内容。")
        if "fault_description" in changes:
            changes["fault_description"] = changes["fault_description"].strip()
            if not changes["fault_description"]:
                raise HTTPException(status_code=422, detail="请填写故障描述。")
        if "handled_by" in changes:
            changes["handled_by"] = changes["handled_by"].strip()
            if not changes["handled_by"]:
                raise HTTPException(status_code=422, detail="请填写处理人。")
        if "resolution" in changes:
            changes["resolution"] = changes["resolution"].strip()
            if not changes["resolution"]:
                raise HTTPException(status_code=422, detail="请填写处理内容。")
        if "maintenance_date" in changes:
            changes["maintenance_date"] = changes["maintenance_date"].isoformat()
        if "cost" in changes:
            changes["cost_cents"] = _money_to_cents(changes.pop("cost"))
        changes["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in changes)
        conn.execute(
            f"UPDATE maintenance_history SET {assignments} WHERE id = ? AND asset_id = ?",
            [*changes.values(), record_id, asset_id],
        )
        return _history_dict(_history_row(conn, asset_id, record_id))

