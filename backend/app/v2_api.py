"""Version 2 CAD, planning and lifecycle API routes."""

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .analytics import capture_utilization, maintenance_sla, printable_report, report_csv, utilization_series
from .copilot import compile_constraints, stage_allocations
from .depreciation import Method, depreciation_schedule
from .dxf_diff import compare_dxf
from .optimizer import PlanningConstraints, optimize_allocation
from .schemas import OwnershipType, Point2D, Role, RoomStatus, WorkflowOrderOut


class DiffRequest(BaseModel):
    old_dxf: str = Field(max_length=10_000_000)
    new_dxf: str = Field(max_length=10_000_000)
    scale_to_meter: float = Field(default=1, gt=0)
    ignored_layers: set[str] | None = Field(default=None, examples=[["GRID", "AXIS"]])


class PlanRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "prompt": "最多搬迁 2 间，保留公共会议室",
        "use_llm": False,
    }]})

    prompt: str = Field(default="", max_length=2000, examples=["最多搬迁 2 间，保留公共会议室"])
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    use_llm: bool = False


class AllocationMove(BaseModel):
    room_id: int = Field(gt=0, examples=[1])
    room_version: int = Field(gt=0, examples=[1])
    to_department_id: int | None = Field(default=None, gt=0)


class DraftBatch(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "moves": [{"room_id": 1, "room_version": 1, "to_department_id": 2}],
        "reason": "星云协作区调配",
    }]})

    moves: list[AllocationMove] = Field(min_length=1, max_length=500)
    reason: str = Field(default="智能空间规划", max_length=800)


class RoomImport(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "room_code": "N101", "room_name": "星云协作室",
        "gross_area_sqm": 50, "usable_area_sqm": 41,
    }]})

    room_code: str = Field(min_length=1, max_length=80, examples=["N101"])
    room_name: str = Field(min_length=1, max_length=160, examples=["星云协作室"])
    room_type: str = "office"
    layer_name: str = "ROOM"
    gross_area_sqm: float = Field(gt=0, allow_inf_nan=False, examples=[50])
    usable_area_sqm: float = Field(gt=0, allow_inf_nan=False, examples=[41])
    ownership_type: OwnershipType = OwnershipType.SELF_OWNED
    certificate_no: str = ""
    status: RoomStatus = RoomStatus.VACANT
    department_id: int | None = Field(default=None, gt=0)
    workstation_capacity: int = Field(default=0, ge=0)
    asset_original_value: float = Field(default=0, ge=0, allow_inf_nan=False)
    accumulated_depreciation: float = Field(default=0, ge=0, allow_inf_nan=False)
    polygon_json: list[Point2D] = Field(default_factory=list)
    svg_path: str = ""
    centroid_x: float = 0
    centroid_y: float = 0

    @model_validator(mode="after")
    def validate_totals(self):
        if self.usable_area_sqm > self.gross_area_sqm:
            raise ValueError("Usable area exceeds gross area.")
        if self.accumulated_depreciation > self.asset_original_value:
            raise ValueError("Accumulated depreciation exceeds original value.")
        return self


def load_rooms(conn):
    return [dict(row) for row in conn.execute("SELECT * FROM rooms ORDER BY id")]


def register_v2_routes(app, get_db, get_actor):
    @app.post("/api/dxf/diff", tags=["CAD"], summary="Compare two ASCII DXF floor revisions")
    def diff(req: DiffRequest):
        try:
            return compare_dxf(req.old_dxf, req.new_dxf, scale_to_meter=req.scale_to_meter,
                               ignored_layers=req.ignored_layers)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/planning/preview", tags=["Planning"], summary="Compile constraints and solve without creating orders")
    def preview(req: PlanRequest, conn=Depends(get_db)):
        rooms = load_rooms(conn)
        departments = [dict(row) for row in conn.execute("SELECT * FROM departments")]
        try:
            options = compile_constraints(req.prompt, rooms, req.constraints, req.use_llm)
            return optimize_allocation(departments, rooms, options)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Planning adapter request failed.") from exc
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/planning/drafts", tags=["Planning"], response_model=list[WorkflowOrderOut], status_code=201)
    def drafts(req: DraftBatch, actor_ctx=Depends(get_actor), conn=Depends(get_db)):
        if len({move.room_id for move in req.moves}) != len(req.moves):
            raise HTTPException(422, "Each room may appear only once in a draft batch.")
        conn.execute("BEGIN IMMEDIATE")
        return stage_allocations(conn, req.moves, *actor_ctx, reason=req.reason)

    @app.get("/api/analytics/utilization", tags=["Lifecycle"])
    def utilization(start: date | None = None, end: date | None = None,
                    floor_id: int | None = None, conn=Depends(get_db)):
        end = end or datetime.now(timezone.utc).date()
        start = start or end - timedelta(days=29)
        if not 0 <= (end - start).days <= 366:
            raise HTTPException(422, "Select a range of up to 367 days.")
        return utilization_series(conn, start, end, floor_id)

    @app.get("/api/analytics/maintenance-sla", tags=["Lifecycle"])
    def sla(hours: int = Query(default=48, ge=1, le=8760), conn=Depends(get_db)):
        return maintenance_sla(conn, datetime.now(timezone.utc), hours)

    @app.get("/api/reports/depreciation.{format}", tags=["Lifecycle"])
    def depreciation(
        format: Literal["json", "csv", "html"], method: Method = Method.STRAIGHT_LINE,
        years: int = Query(default=10, ge=1, le=100), residual_pct: float = Query(default=5, ge=0, le=100),
        monthly: bool = False, room_id: int | None = None, conn=Depends(get_db),
    ):
        rows = [
            dict(room_id=room["id"], room_code=room["room_code"], original_value=room["asset_original_value"],
                 residual_pct=residual_pct, method=method.value, **period)
            for room in load_rooms(conn)
            if (room_id is None or room["id"] == room_id) and room["asset_original_value"] > 0
            for period in depreciation_schedule(
                room["asset_original_value"], room["asset_original_value"] * residual_pct / 100,
                years, method, monthly,
            )
        ]
        columns = ("room_id", "room_code", "original_value", "residual_pct", "method", "year", "month",
                   "opening", "depreciation", "accumulated", "closing")
        if format == "html":
            return HTMLResponse(printable_report(rows, columns, "Nebula Tech Park · Depreciation audit"))
        if format == "csv":
            return Response(report_csv(rows, columns), media_type="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="depreciation.csv"'})
        return rows

    @app.get("/api/floors/{floor_id}/rooms/batch", tags=["Lifecycle"], response_model=list[RoomImport])
    def export_rooms(floor_id: int, conn=Depends(get_db)):
        rows = conn.execute("SELECT * FROM rooms WHERE floor_id = ? ORDER BY room_code", (floor_id,))
        return [{**dict(row), "polygon_json": json.loads(row["polygon_json"])} for row in rows]

    @app.post("/api/floors/{floor_id}/rooms/batch", tags=["Lifecycle"], status_code=201)
    def import_rooms(floor_id: int, rooms: list[RoomImport], actor_ctx=Depends(get_actor),
                     conn=Depends(get_db)):
        if actor_ctx[1] not in {Role.ADMIN, Role.MANAGER}:
            raise HTTPException(403, "Room import requires admin or manager.")
        if not 1 <= len(rooms) <= 2000:
            raise HTTPException(422, "Provide between 1 and 2000 rooms.")
        if not conn.execute("SELECT 1 FROM floors WHERE id = ?", (floor_id,)).fetchone():
            raise HTTPException(404, "Floor does not exist.")
        data = [room.model_dump(mode="json") for room in rooms]
        columns = tuple(RoomImport.model_fields)
        try:
            conn.executemany(
                f"INSERT INTO rooms (floor_id, {', '.join(columns)}) VALUES "
                f"({', '.join('?' for _ in range(len(columns) + 1))})",
                [(floor_id, *[json.dumps(row[key]) if key == "polygon_json" else row[key] for key in columns])
                 for row in data],
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "Duplicate room code or unknown department.") from exc
        capture_utilization(conn)
        conn.commit()
        return {"imported": len(rooms)}
