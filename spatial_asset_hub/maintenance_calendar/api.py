"""Maintenance plans kept separate from fault repair orders."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from backend.app.qr_auth import Principal

READ_ROLES = ("admin", "manager", "requester", "auditor")
WRITE_ROLES = ("admin", "manager", "requester")


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    asset_id: str = Field(min_length=1, max_length=120)
    due_date: date
    interval_days: int = Field(default=30, gt=0)
    last_maintained_on: date | None = None
    maintenance_note: str = Field(default="", max_length=2000)
    task: str = Field(default="周期保养", min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str = Field(default="未指定", min_length=1, max_length=120, pattern=r".*\S.*")


class ScheduleUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    due_date: date
    interval_days: int = Field(default=30, gt=0)
    last_maintained_on: date | None = None
    maintenance_note: str = Field(default="", max_length=2000)
    task: str | None = Field(default=None, min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str | None = Field(default=None, min_length=1, max_length=120, pattern=r".*\S.*")


class NextScheduleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    due_date: date
    task: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")
    assignee: str = Field(min_length=1, max_length=120, pattern=r".*\S.*")


class CompleteRequest(BaseModel):
    completion_note: str | None = Field(default=None, max_length=2000)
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
    asset_type = str(row["asset_type"])
    schedule = {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "asset_name": str(row["asset_name"]),
        "asset_type": asset_type,
        "category": asset_type,
        "room_id": row["room_id"],
        "room_code": row["room_code"],
        "room_name": row["room_name"],
        "due_date": str(row["due_date"]),
        "interval_days": int(row["interval_days"]),
        "last_maintained_on": row["last_maintained_on"],
        "maintenance_note": str(row["maintenance_note"]),
        "completion_note": (
            str(row["completion_note"]) if row["status"] == "completed" else None
        ),
        "task": str(row["task"]),
        "assignee": str(row["assignee"]),
        "status": str(row["status"]),
        "created_by": str(row["created_by"]),
        "created_at": str(row["created_at"]),
        "completed_at": row["completed_at"],
        "completed_by": row["completed_by"],
        "next_schedule_id": row["next_schedule_id"],
    }
    due_date = date.fromisoformat(str(row["due_date"]))
    schedule["due_status"] = (
        "overdue" if due_date < date.today()
        else "upcoming" if due_date <= date.today() + timedelta(days=30)
        else None
    ) if row["status"] == "scheduled" else None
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


def _filtered_rows(
    conn: sqlite3.Connection,
    *,
    room_id: int | None,
    from_date: date | None,
    to_date: date | None,
    status: str,
    asset_type: str | None,
    category: str | None,
    due_status: str,
) -> list[sqlite3.Row]:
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
    if asset_type is not None:
        clauses.append("a.asset_type = ?")
        values.append(asset_type)
    if category is not None:
        clauses.append("a.asset_type = ?")
        values.append(category)
    if due_status == "overdue":
        clauses.append("s.status = 'scheduled' AND s.due_date < ?")
        values.append(date.today().isoformat())
    elif due_status == "upcoming":
        clauses.append("s.status = 'scheduled' AND s.due_date >= ? AND s.due_date <= ?")
        values.extend(
            (date.today().isoformat(), (date.today() + timedelta(days=30)).isoformat())
        )
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return conn.execute(
        _schedule_select() + where + " ORDER BY s.due_date, s.id", values
    ).fetchall()


def register_maintenance_calendar_routes(app, get_db, auth) -> None:
    def list_filters(
        room_id: int | None,
        from_date: date | None,
        to_date: date | None,
        status: str,
        asset_type: str | None,
        category: str | None,
        due_status: str,
    ) -> dict:
        if from_date is not None and to_date is not None and from_date > to_date:
            raise HTTPException(422, "结束日期不能早于开始日期。")
        return {
            "room_id": room_id,
            "from_date": from_date,
            "to_date": to_date,
            "status": status,
            "asset_type": asset_type,
            "category": category,
            "due_status": due_status,
        }

    @app.get("/api/maintenance-calendar", tags=["保养计划"])
    def list_schedules(
        room_id: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        status: Literal["scheduled", "completed", "all"] = "scheduled",
        asset_type: str | None = None,
        category: str | None = None,
        due_status: Literal["overdue", "upcoming", "all"] = "all",
        _principal: Principal = Depends(auth.require_roles(*READ_ROLES)),
        conn=Depends(get_db),
    ) -> list[dict]:
        filters = list_filters(
            room_id, from_date, to_date, status, asset_type, category, due_status
        )
        rows = _filtered_rows(conn, **filters)
        return [_schedule_dict(row) for row in rows]

    @app.get("/api/maintenance-calendar/export.csv", tags=["保养计划"])
    def export_schedules(
        room_id: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        status: Literal["scheduled", "completed", "all"] = "scheduled",
        asset_type: str | None = None,
        category: str | None = None,
        due_status: Literal["overdue", "upcoming", "all"] = "all",
        _principal: Principal = Depends(auth.require_roles(*READ_ROLES)),
        conn=Depends(get_db),
    ) -> Response:
        filters = list_filters(
            room_id, from_date, to_date, status, asset_type, category, due_status
        )
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "计划编号", "设备编号", "设备名称", "设备类型", "房间", "维护项目",
                "负责人", "下次维护日期", "周期(天)", "上次维护日期", "维护备注", "状态",
            ]
        )
        for row in _filtered_rows(conn, **filters):
            writer.writerow(
                [
                    row["id"], row["asset_id"], row["asset_name"], row["asset_type"],
                    row["room_code"] or "", row["task"], row["assignee"], row["due_date"],
                    row["interval_days"], row["last_maintained_on"] or "",
                    row["maintenance_note"], row["status"],
                ]
            )
        return Response(
            "\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="maintenance_calendar.csv"'},
        )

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

    @app.post("/api/maintenance-calendar", tags=["保养计划"], status_code=201)
    def create_schedule(
        request: ScheduleRequest,
        principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        _require_asset(conn, request.asset_id)
        now = _now()
        cursor = conn.execute(
            """INSERT INTO maintenance_schedules
                   (asset_id, due_date, interval_days, last_maintained_on,
                    maintenance_note, task, assignee, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                request.asset_id,
                request.due_date.isoformat(),
                request.interval_days,
                request.last_maintained_on.isoformat() if request.last_maintained_on else None,
                request.maintenance_note,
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
        updates: dict[str, object] = {
            "due_date": request.due_date.isoformat(),
        }
        fields_set = request.model_fields_set
        if request.task is not None:
            updates["task"] = request.task
        if request.assignee is not None:
            updates["assignee"] = request.assignee
        if "interval_days" in fields_set:
            updates["interval_days"] = request.interval_days
        if "last_maintained_on" in fields_set:
            updates["last_maintained_on"] = (
                request.last_maintained_on.isoformat()
                if request.last_maintained_on is not None else None
            )
        if "maintenance_note" in fields_set:
            updates["maintenance_note"] = request.maintenance_note
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE maintenance_schedules SET {assignments} WHERE id = ?",
            [*updates.values(), schedule_id],
        )
        return _get_schedule(conn, schedule_id)

    @app.post("/api/maintenance-calendar/{schedule_id}/complete", tags=["保养计划"])
    def complete_schedule(
        schedule_id: int,
        request: CompleteRequest,
        principal: Principal = Depends(auth.require_roles(*WRITE_ROLES)),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            """SELECT asset_id, due_date, interval_days, maintenance_note,
                      task, assignee, status
               FROM maintenance_schedules WHERE id = ?""",
            (schedule_id,),
        ).fetchone()
        if current is None:
            raise HTTPException(404, "保养安排不存在。")
        if current["status"] != "scheduled":
            raise HTTPException(409, "这项保养已经完成。")

        completion_date = date.today()
        completion_note = request.completion_note or ""
        interval_days = int(current["interval_days"])
        next_schedule = request.next_schedule
        if next_schedule is None:
            next_schedule = NextScheduleRequest(
                due_date=completion_date + timedelta(days=interval_days),
                task=str(current["task"]),
                assignee=str(current["assignee"]),
            )
        elif next_schedule.due_date <= max(
            completion_date, date.fromisoformat(str(current["due_date"]))
        ):
            raise HTTPException(422, "下一次保养日期必须晚于本次完成日期和原计划日期。")

        now = _now()
        cursor = conn.execute(
            """INSERT INTO maintenance_schedules
                   (asset_id, due_date, interval_days, last_maintained_on,
                    maintenance_note, task, assignee, created_by, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                current["asset_id"],
                next_schedule.due_date.isoformat(),
                interval_days,
                completion_date.isoformat(),
                current["maintenance_note"],
                next_schedule.task,
                next_schedule.assignee,
                principal.username,
                now,
            ),
        )
        next_id = int(cursor.lastrowid)
        conn.execute(
            """UPDATE maintenance_schedules
               SET status = 'completed', completed_at = ?, completed_by = ?,
                   last_maintained_on = ?, completion_note = ?, next_schedule_id = ?
               WHERE id = ?""",
            (
                now,
                principal.username,
                completion_date.isoformat(),
                completion_note,
                next_id,
                schedule_id,
            ),
        )
        return _get_schedule(conn, schedule_id)
