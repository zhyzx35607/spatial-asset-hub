"""Maintenance plans kept separate from fault repair orders."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.app.qr_auth import Principal

READ_ROLES = ("admin", "manager", "requester", "auditor")
WRITE_ROLES = ("admin", "manager", "requester")


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    asset_id: str = Field(min_length=1, max_length=120)
    due_date: date
    task: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")


class ScheduleUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    due_date: date
    task: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")


class NextScheduleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    due_date: date
    task: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")


class CompleteRequest(BaseModel):
    next_schedule: NextScheduleRequest | None = None


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _schedule_select() -> str:
    return """
        SELECT s.*, a.name AS asset_name, a.asset_type,
               a.assigned_room_id AS room_id, r.room_code, r.room_name,
               n.due_date AS next_due_date, n.task AS next_task,
               n.assignee AS next_assignee
        FROM maintenance_schedules s
        JOIN room_assets a ON a.asset_id = s.asset_id
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        LEFT JOIN maintenance_schedules n ON n.id = s.next_schedule_id
    """


def _schedule_dict(row: sqlite3.Row) -> dict:
    schedule = {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_name": str(row["asset_name"]),
        "asset_type": str(row["asset_type"]),
        "room_id": row["room_id"],
        "room_code": row["room_code"],
        "room_name": row["room_name"],
        "due_date": str(row["due_date"]),
        "task": str(row["task"]),
        "assignee": str(row["assignee"]),
        "status": str(row["status"]),
        "created_by": str(row["created_by"]),
        "created_at": str(row["created_at"]),
        "completed_at": row["completed_at"],
        "completed_by": row["completed_by"],
        "next_schedule_id": row["next_schedule_id"],
    }
    if row["next_schedule_id"] is not None:
        schedule["next_schedule"] = {
            "id": int(row["next_schedule_id"]),
            "due_date": str(row["next_due_date"]),
            "task": str(row["next_task"]),
            "assignee": str(row["next_assignee"]),
        }
    else:
        schedule["next_schedule"] = None
    return schedule


def _get_schedule(conn: sqlite3.Connection, schedule_id: int) -> dict:
    row = conn.execute(
        _schedule_select() + " WHERE s.id = ?", (schedule_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "保养安排不存在。")
    return _schedule_dict(row)


def _require_asset(conn: sqlite3.Connection, asset_id: str) -> None:
    if conn.execute(
        "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
    ).fetchone() is None:
        raise HTTPException(404, "设备不存在。")


def register_maintenance_calendar_routes(app, get_db, auth) -> None:
    @app.get("/api/maintenance-calendar", tags=["保养计划"])
    def list_schedules(
        room_id: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        status: Literal["scheduled", "completed", "all"] = "scheduled",
        _principal: Principal = Depends(auth.require_roles(*READ_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        if from_date is not None and to_date is not None and from_date > to_date:
            raise HTTPException(422, "结束日期不能早于开始日期。")
        clauses: list[str] = []
        values: list[object] = []
        if room_id is not None:
            clauses.append("a.assigned_room_id = ?")
            values.append(room_id)
        if from_date is not None:
            clauses.append("s.due_date >= ?")
            values.append(from_date.isoformat())
        if to_date is not None:
            clauses.append("s.due_date <= ?")
            values.append(to_date.isoformat())
        if status != "all":
            clauses.append("s.status = ?")
            values.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = conn.execute(
            _schedule_select() + where + " ORDER BY s.due_date, s.id", values
        ).fetchall()
        return [_schedule_dict(row) for row in rows]

    @app.get("/api/maintenance-calendar/assets/{asset_id}", tags=["保养计划"])
    def get_asset_schedules(
        asset_id: str,
        _principal: Principal = Depends(auth.require_roles(*READ_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        asset = conn.execute(
            """SELECT a.asset_id, a.name, a.asset_type, a.serial_number,
                      a.assigned_room_id AS room_id, r.room_code, r.room_name
               FROM room_assets a LEFT JOIN rooms r ON r.id = a.assigned_room_id
               WHERE a.asset_id = ?""",
            (asset_id,),
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "设备不存在。")
        rows = conn.execute(
            _schedule_select()
            + " WHERE s.asset_id = ? ORDER BY s.due_date DESC, s.id DESC",
            (asset_id,),
        ).fetchall()
        return {
            "asset": dict(asset),
            "schedules": [_schedule_dict(row) for row in rows],
        }

    @app.post(
        "/api/maintenance-calendar", tags=["保养计划"], status_code=201
    )
    def create_schedule(
        request: ScheduleRequest,
        principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        _require_asset(conn, request.asset_id)
        now = _now()
        cursor = conn.execute(
            """INSERT INTO maintenance_schedules
                   (asset_id, due_date, task, assignee, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                request.asset_id,
                request.due_date.isoformat(),
                request.task,
                request.assignee,
                principal.username,
                now,
            ),
        )
        return _get_schedule(conn, int(cursor.lastrowid))

    @app.put("/api/maintenance-calendar/{schedule_id}", tags=["保养计划"])
    def update_schedule(
        schedule_id: int,
        request: ScheduleUpdateRequest,
        _principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT status FROM maintenance_schedules WHERE id = ?", (schedule_id,)
        ).fetchone()
        if current is None:
            raise HTTPException(404, "保养安排不存在。")
        if current["status"] != "scheduled":
            raise HTTPException(409, "已完成的保养安排不能编辑。")
        conn.execute(
            """UPDATE maintenance_schedules
               SET due_date = ?, task = ?, assignee = ? WHERE id = ?""",
            (request.due_date.isoformat(), request.task, request.assignee, schedule_id),
        )
        return _get_schedule(conn, schedule_id)

    @app.post(
        "/api/maintenance-calendar/{schedule_id}/complete", tags=["保养计划"]
    )
    def complete_schedule(
        schedule_id: int,
        request: CompleteRequest,
        principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT asset_id, due_date, status FROM maintenance_schedules WHERE id = ?",
            (schedule_id,),
        ).fetchone()
        if current is None:
            raise HTTPException(404, "保养安排不存在。")
        if current["status"] != "scheduled":
            raise HTTPException(409, "这项保养已经完成。")
        next_id = None
        now = _now()
        if request.next_schedule is not None:
            if request.next_schedule.due_date.isoformat() <= str(current["due_date"]):
                raise HTTPException(422, "下一次保养日期必须晚于本次安排日期。")
            cursor = conn.execute(
                """INSERT INTO maintenance_schedules
                       (asset_id, due_date, task, assignee, created_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    current["asset_id"],
                    request.next_schedule.due_date.isoformat(),
                    request.next_schedule.task,
                    request.next_schedule.assignee,
                    principal.username,
                    now,
                ),
            )
            next_id = int(cursor.lastrowid)
        conn.execute(
            """UPDATE maintenance_schedules
               SET status = 'completed', completed_at = ?, completed_by = ?,
                   next_schedule_id = ?
               WHERE id = ?""",
            (now, principal.username, next_id, schedule_id),
        )
        return _get_schedule(conn, schedule_id)
