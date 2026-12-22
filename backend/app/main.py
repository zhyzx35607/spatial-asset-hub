"""SpatialAssetHub FastAPI Application Entrypoint.

Provides REST endpoints for:
- 4-level spatial hierarchy (`campuses` -> `buildings` -> `floors` -> `rooms`)
- Pure-Python ASCII `.dxf` floorplan live preview & ledger import
- Department quota accounting & over-quota early-warning analytics
- 5-type lifecycle workflow orders with RBAC, integer `version` optimistic locking & audit trail
- KPI dashboard overview & UTF-8 CSV statement export
"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Iterator

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

for source_root in Path(__file__).resolve().parents:
    if (source_root / "spatial_asset_hub").is_dir():
        sys.path.insert(0, str(source_root))
        break

from .analytics import capture_utilization
from spatial_asset_hub.asset_labels.api import register_asset_label_routes
from spatial_asset_hub.floorplan_map.api import register_floorplan_map_routes
from spatial_asset_hub.repair_requests.api import register_repair_request_routes
from spatial_asset_hub.room_inventory.api import register_room_inventory_routes
from spatial_asset_hub.room_stocktakes.api import register_room_stocktake_routes
from spatial_asset_hub.room_move.api import register_room_move_routes
from .checkout import register_checkout_routes, room_out
from .asset_depreciation import register_asset_depreciation_routes

from .database import db_session, init_schema, row_to_room_dict
from .dxf_parser import parse_dxf_floorplan
from .floorplans import register_floorplan_routes
from .quota_engine import evaluate_department_quotas
from .qr_auth import QrSessionAuth
from .room_audits import register_room_audit_routes
from .schemas import (
    AuditLogOut,
    BuildingOut,
    CampusOut,
    DashboardOverviewOut,
    DepartmentOut,
    DxfImportRequest,
    DxfParseResult,
    FloorOut,
    OwnershipType,
    QuotaSummaryOut,
    Role,
    RoomOut,
    RoomStatus,
    WorkflowCreateRequest,
    WorkflowOrderOut,
    WorkflowStatus,
    WorkflowTransitionRequest,
    WorkflowType,
)
from .seed import seed_demo_data
from .v2_api import register_v2_routes
from .workflows import (
    create_workflow_order,
    list_audit_logs,
    transition_workflow_order,
)
from spatial_asset_hub.equipment_checkout.api import register_equipment_checkout_routes
from spatial_asset_hub.equipment_reservations.api import register_equipment_reservation_routes
from spatial_asset_hub.maintenance_orders.api import register_maintenance_order_routes
from spatial_asset_hub.maintenance_calendar.api import register_maintenance_calendar_routes
from spatial_asset_hub.asset_warranty.api import register_asset_warranty_routes
from spatial_asset_hub.asset_models.api import register_asset_model_routes
from spatial_asset_hub.asset_models import backfill_model_spatial_metadata
from spatial_asset_hub.asset_quick_guides.api import register_asset_quick_guide_routes
from spatial_asset_hub.maintenance_history.api import register_maintenance_history_routes
from spatial_asset_hub.asset_files.api import register_asset_original_file_routes

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BACKEND_ROOT / "spatial_asset_hub.db"
SAMPLE_DXF_DIR = BACKEND_ROOT / "sample_data"


def create_app(db_path: str | Path | None = None, seed: bool = True) -> FastAPI:
    resolved_db = Path(
        db_path or os.environ.get("SPATIAL_HUB_DB_PATH") or DEFAULT_DB_PATH
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with db_session(resolved_db) as conn:
            init_schema(conn)
            backfill_model_spatial_metadata(conn)
            if seed:
                seed_demo_data(conn, sample_dir=SAMPLE_DXF_DIR)
            capture_utilization(conn)
        yield

    app = FastAPI(
        title="空间资产中枢 API",
        version="2.0.0",
        description=(
            "提供园区空间台账、CAD/DXF 图纸解析、部门面积定额、资产生命周期管理、"
            "按楼层或房间盘点设备，以及版本校验的空间审批流程。"
        ),
        lifespan=lifespan,
    )
    app.state.db_path = resolved_db
    app.state.qr_auth = QrSessionAuth.from_environment()
    app.state.qr_auth.register_routes(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "Content-Disposition",
            "X-Exported-Count",
            "X-Missing-Asset-Ids",
            "X-Missing-Preview-Asset-Ids",
        ],
    )

    def get_db() -> Iterator[Any]:
        with db_session(app.state.db_path) as conn:
            yield conn

    def get_actor_context(
        x_actor: str = Header(default="admin.nebula", alias="X-Actor"),
        x_role: str = Header(default="admin", alias="X-Role"),
    ) -> tuple[str, Role]:
        try:
            role = Role(x_role.lower().strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid X-Role header '{x_role}'. Expected admin|manager|requester|auditor.",
            ) from exc
        actor = x_actor.strip() or "anonymous"
        return actor, role

    @app.get("/api/health")
    def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "SpatialAssetHub", "version": "2.0.0"}

    @app.get("/api/campuses", response_model=list[CampusOut])
    def list_campuses(conn=Depends(get_db)) -> list[CampusOut]:
        rows = conn.execute("SELECT * FROM campuses ORDER BY id ASC").fetchall()
        return [CampusOut(**dict(r)) for r in rows]

    @app.get("/api/buildings", response_model=list[BuildingOut])
    def list_buildings(
        campus_id: int | None = Query(default=None),
        conn=Depends(get_db),
    ) -> list[BuildingOut]:
        if campus_id is not None:
            rows = conn.execute(
                "SELECT * FROM buildings WHERE campus_id = ? ORDER BY code ASC",
                (campus_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM buildings ORDER BY code ASC").fetchall()
        return [BuildingOut(**dict(r)) for r in rows]

    @app.get("/api/floors", response_model=list[FloorOut])
    def list_floors(
        building_id: int | None = Query(default=None),
        conn=Depends(get_db),
    ) -> list[FloorOut]:
        sql = """
            SELECT
                f.*,
                b.code AS building_code,
                b.name AS building_name,
                COUNT(r.id) AS room_count,
                COALESCE(SUM(r.usable_area_sqm), 0) AS total_usable_area_sqm
            FROM floors f
            JOIN buildings b ON b.id = f.building_id
            LEFT JOIN rooms r ON r.floor_id = f.id
        """
        params: list[Any] = []
        if building_id is not None:
            sql += " WHERE f.building_id = ?"
            params.append(building_id)
        sql += " GROUP BY f.id ORDER BY b.code ASC, f.floor_number ASC"
        rows = conn.execute(sql, params).fetchall()
        return [
            FloorOut(
                id=int(r["id"]),
                building_id=int(r["building_id"]),
                building_code=str(r["building_code"]),
                building_name=str(r["building_name"]),
                floor_number=int(r["floor_number"]),
                floor_label=str(r["floor_label"]),
                elevation_m=float(r["elevation_m"]),
                dxf_source_name=r["dxf_source_name"],
                svg_view_box=str(r["svg_view_box"]),
                room_count=int(r["room_count"]),
                total_usable_area_sqm=round(float(r["total_usable_area_sqm"]), 2),
            )
            for r in rows
        ]

    @app.get("/api/departments", response_model=list[DepartmentOut])
    def list_departments(conn=Depends(get_db)) -> list[DepartmentOut]:
        rows = conn.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()
        return [DepartmentOut(**dict(r)) for r in rows]

    @app.get("/api/rooms", response_model=list[RoomOut])
    def list_rooms(
        floor_id: int | None = Query(default=None),
        building_id: int | None = Query(default=None),
        department_id: int | None = Query(default=None),
        status: RoomStatus | None = Query(default=None),
        conn=Depends(get_db),
    ) -> list[RoomOut]:
        clauses: list[str] = []
        params: list[Any] = []
        if floor_id is not None:
            clauses.append("r.floor_id = ?")
            params.append(floor_id)
        if building_id is not None:
            clauses.append("f.building_id = ?")
            params.append(building_id)
        if department_id is not None:
            clauses.append("r.department_id = ?")
            params.append(department_id)
        if status is not None:
            clauses.append("r.status = ?")
            params.append(status.value)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT
                r.*,
                f.building_id,
                b.campus_id,
                d.name AS department_name,
                l.borrower AS current_holder,
                l.due_date AS checkout_due_date
            FROM rooms r
            JOIN floors f ON f.id = r.floor_id
            JOIN buildings b ON b.id = f.building_id
            LEFT JOIN departments d ON d.id = r.department_id
            LEFT JOIN checkout_loans l ON l.room_id = r.id AND l.returned_at IS NULL
            {where_sql}
            ORDER BY r.room_code ASC
            """,
            params,
        ).fetchall()
        return [RoomOut(**room_out(r)) for r in rows]

    @app.get("/api/rooms/{room_id}", response_model=RoomOut)
    def get_room(room_id: int, conn=Depends(get_db)) -> RoomOut:
        row = conn.execute(
            """
            SELECT
                r.*,
                f.building_id,
                b.campus_id,
                d.name AS department_name,
                l.borrower AS current_holder,
                l.due_date AS checkout_due_date
            FROM rooms r
            JOIN floors f ON f.id = r.floor_id
            JOIN buildings b ON b.id = f.building_id
            LEFT JOIN departments d ON d.id = r.department_id
            LEFT JOIN checkout_loans l ON l.room_id = r.id AND l.returned_at IS NULL
            WHERE r.id = ?
            """,
            (room_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Room {room_id} not found.")
        return RoomOut(**room_out(row))

    @app.post("/api/dxf/parse", response_model=DxfParseResult)
    async def parse_dxf_upload(
        file: UploadFile | None = File(default=None),
        dxf_content: str | None = Form(default=None),
        scale_to_meter: float = Form(default=1.0),
        usable_ratio: float = Form(default=0.82),
    ) -> DxfParseResult:
        raw_text = dxf_content
        if file is not None:
            raw_bytes = await file.read()
            raw_text = raw_bytes.decode("utf-8", errors="replace")
        if not raw_text:
            raise HTTPException(
                status_code=422, detail="Either multipart 'file' or 'dxf_content' must be provided."
            )
        try:
            return parse_dxf_floorplan(
                raw_text,
                scale_to_meter=scale_to_meter,
                usable_ratio=usable_ratio,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/dxf/parse-json", response_model=DxfParseResult)
    def parse_dxf_json(req: DxfImportRequest, layers: str | None = Query(default=None)) -> DxfParseResult:
        try:
            return parse_dxf_floorplan(
                req.dxf_content,
                scale_to_meter=req.scale_to_meter,
                usable_ratio=req.usable_ratio,
                ignored_layers=set(layers.split(",")) if layers is not None else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/floors/{floor_id}/import-dxf", response_model=list[RoomOut])
    def import_dxf_to_floor(
        floor_id: int,
        req: DxfImportRequest,
        actor_ctx: tuple[str, Role] = Depends(get_actor_context),
        conn=Depends(get_db),
    ) -> list[RoomOut]:
        _, role = actor_ctx
        if role not in {Role.ADMIN, Role.MANAGER}:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{role.value}' is not authorized to import floorplan DXF.",
            )

        floor_row = conn.execute(
            "SELECT f.*, b.campus_id FROM floors f JOIN buildings b ON b.id = f.building_id WHERE f.id = ?",
            (floor_id,),
        ).fetchone()
        if floor_row is None:
            raise HTTPException(status_code=404, detail=f"Floor {floor_id} not found.")

        try:
            parsed = parse_dxf_floorplan(
                req.dxf_content,
                scale_to_meter=req.scale_to_meter,
                usable_ratio=req.usable_ratio,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if req.replace_existing:
            conn.execute("DELETE FROM rooms WHERE floor_id = ?", (floor_id,))

        conn.execute(
            "UPDATE floors SET dxf_source_name = ?, svg_view_box = ? WHERE id = ?",
            (req.source_name, parsed.view_box, floor_id),
        )

        for rm in parsed.rooms:
            workstations = max(2, int(rm.usable_area_sqm // 7.5))
            est_val = round(rm.gross_area_sqm * 6500.0, 2)
            conn.execute(
                """
                INSERT INTO rooms (
                    floor_id, room_code, room_name, room_type, layer_name,
                    gross_area_sqm, usable_area_sqm, ownership_type, certificate_no,
                    status, department_id, workstation_capacity,
                    asset_original_value, accumulated_depreciation,
                    polygon_json, svg_path, centroid_x, centroid_y, version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, 0, ?, ?, ?, ?, 1)
                ON CONFLICT(floor_id, room_code) DO UPDATE SET
                    room_name = excluded.room_name,
                    layer_name = excluded.layer_name,
                    gross_area_sqm = excluded.gross_area_sqm,
                    usable_area_sqm = excluded.usable_area_sqm,
                    polygon_json = excluded.polygon_json,
                    svg_path = excluded.svg_path,
                    centroid_x = excluded.centroid_x,
                    centroid_y = excluded.centroid_y,
                    version = rooms.version + 1
                """,
                (
                    floor_id,
                    rm.room_code,
                    rm.room_name,
                    "lab" if "LAB" in rm.layer.upper() else "office",
                    rm.layer,
                    rm.gross_area_sqm,
                    rm.usable_area_sqm,
                    req.default_ownership.value,
                    f"CERT-DXF-{floor_id}-{rm.index:03d}",
                    RoomStatus.VACANT.value,
                    workstations,
                    est_val,
                    json.dumps([p.model_dump() for p in rm.vertices]),
                    rm.svg_path,
                    rm.centroid.x,
                    rm.centroid.y,
                ),
            )

        capture_utilization(conn)
        rows = conn.execute(
            """
            SELECT r.*, f.building_id, b.campus_id, d.name AS department_name
            FROM rooms r
            JOIN floors f ON f.id = r.floor_id
            JOIN buildings b ON b.id = f.building_id
            LEFT JOIN departments d ON d.id = r.department_id
            WHERE r.floor_id = ?
            ORDER BY r.room_code ASC
            """,
            (floor_id,),
        ).fetchall()
        return [RoomOut(**row_to_room_dict(r)) for r in rows]

    @app.get("/api/quotas", response_model=QuotaSummaryOut)
    def get_department_quotas(conn=Depends(get_db)) -> QuotaSummaryOut:
        depts = [dict(r) for r in conn.execute("SELECT * FROM departments").fetchall()]
        rooms = [dict(r) for r in conn.execute("SELECT * FROM rooms").fetchall()]
        return evaluate_department_quotas(depts, rooms)

    @app.get("/api/workflows", response_model=list[WorkflowOrderOut])
    def list_workflows(
        workflow_type: WorkflowType | None = Query(default=None),
        status: WorkflowStatus | None = Query(default=None),
        room_id: int | None = Query(default=None),
        conn=Depends(get_db),
    ) -> list[WorkflowOrderOut]:
        clauses: list[str] = []
        params: list[Any] = []
        if workflow_type is not None:
            clauses.append("w.workflow_type = ?")
            params.append(workflow_type.value)
        if status is not None:
            clauses.append("w.status = ?")
            params.append(status.value)
        if room_id is not None:
            clauses.append("w.room_id = ?")
            params.append(room_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT
                w.*,
                r.room_code,
                r.room_name,
                d.name AS target_department_name
            FROM workflow_orders w
            JOIN rooms r ON r.id = w.room_id
            LEFT JOIN departments d ON d.id = w.target_department_id
            {where_sql}
            ORDER BY w.id DESC
            """,
            params,
        ).fetchall()
        return [
            WorkflowOrderOut(
                id=int(r["id"]),
                workflow_no=str(r["workflow_no"]),
                workflow_type=WorkflowType(r["workflow_type"]),
                title=str(r["title"]),
                room_id=int(r["room_id"]),
                room_code=str(r["room_code"]),
                room_name=str(r["room_name"]),
                target_department_id=(
                    int(r["target_department_id"])
                    if r["target_department_id"] is not None
                    else None
                ),
                target_department_name=(
                    str(r["target_department_name"])
                    if r["target_department_name"] is not None
                    else None
                ),
                status=WorkflowStatus(r["status"]),
                applicant=str(r["applicant"]),
                approver=str(r["approver"]) if r["approver"] is not None else None,
                reason=str(r["reason"]),
                payload=json.loads(r["payload_json"] or "{}"),
                version=int(r["version"]),
                created_at=str(r["created_at"]),
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]

    @app.post("/api/workflows", response_model=WorkflowOrderOut, status_code=201)
    def create_workflow_endpoint(
        req: WorkflowCreateRequest,
        actor_ctx: tuple[str, Role] = Depends(get_actor_context),
        conn=Depends(get_db),
    ) -> WorkflowOrderOut:
        actor, role = actor_ctx
        return create_workflow_order(conn, req, actor=actor, actor_role=role)

    @app.post("/api/workflows/{order_id}/transition", response_model=WorkflowOrderOut)
    def transition_workflow_endpoint(
        order_id: int,
        req: WorkflowTransitionRequest,
        actor_ctx: tuple[str, Role] = Depends(get_actor_context),
        conn=Depends(get_db),
    ) -> WorkflowOrderOut:
        actor, role = actor_ctx
        return transition_workflow_order(conn, order_id, req, actor=actor, actor_role=role)

    @app.get("/api/workflows/{order_id}/audits", response_model=list[AuditLogOut])
    def get_workflow_audits(order_id: int, conn=Depends(get_db)) -> list[AuditLogOut]:
        return list_audit_logs(conn, workflow_id=order_id)

    @app.get("/api/audits", response_model=list[AuditLogOut])
    def get_all_audits(
        limit: int = Query(default=100, ge=1, le=500),
        conn=Depends(get_db),
    ) -> list[AuditLogOut]:
        return list_audit_logs(conn, limit=limit)

    @app.get("/api/analytics/overview", response_model=DashboardOverviewOut)
    def get_dashboard_overview(conn=Depends(get_db)) -> DashboardOverviewOut:
        campus_cnt = int(conn.execute("SELECT COUNT(*) FROM campuses").fetchone()[0])
        bldg_cnt = int(conn.execute("SELECT COUNT(*) FROM buildings").fetchone()[0])
        floor_cnt = int(conn.execute("SELECT COUNT(*) FROM floors").fetchone()[0])

        rooms = [dict(r) for r in conn.execute("SELECT * FROM rooms").fetchall()]
        depts = [dict(r) for r in conn.execute("SELECT * FROM departments").fetchall()]
        quotas = evaluate_department_quotas(depts, rooms)

        total_gross = round(sum(float(r["gross_area_sqm"]) for r in rooms), 2)
        total_usable = round(sum(float(r["usable_area_sqm"]) for r in rooms), 2)
        occupied_usable = round(
            sum(
                float(r["usable_area_sqm"])
                for r in rooms
                if r["status"] in {RoomStatus.OCCUPIED.value, RoomStatus.RESERVED.value, RoomStatus.LEASED_OUT.value}
            ),
            2,
        )
        vacant_usable = round(
            sum(
                float(r["usable_area_sqm"])
                for r in rooms
                if r["status"] == RoomStatus.VACANT.value
            ),
            2,
        )
        occ_rate = round((occupied_usable / total_usable) * 100.0, 2) if total_usable > 0 else 0.0
        total_ws = sum(int(r["workstation_capacity"]) for r in rooms)
        orig_val = round(sum(float(r["asset_original_value"]) for r in rooms), 2)
        dep_val = sum(float(r["accumulated_depreciation"]) for r in rooms)
        net_val = round(max(0.0, orig_val - dep_val), 2)

        pending_cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM workflow_orders WHERE status IN ('submitted', 'approved')"
            ).fetchone()[0]
        )

        breakdown: dict[str, int] = {s.value: 0 for s in RoomStatus}
        for r in rooms:
            st = str(r["status"])
            breakdown[st] = breakdown.get(st, 0) + 1

        floor_rows = conn.execute(
            """
            SELECT
                f.id AS floor_id,
                b.name AS building_name,
                f.floor_label,
                COUNT(r.id) AS room_count,
                COALESCE(SUM(r.usable_area_sqm), 0) AS usable_sqm,
                COALESCE(SUM(CASE WHEN r.status IN ('occupied', 'reserved', 'leased_out') THEN r.usable_area_sqm ELSE 0 END), 0) AS active_sqm
            FROM floors f
            JOIN buildings b ON b.id = f.building_id
            LEFT JOIN rooms r ON r.floor_id = f.id
            GROUP BY f.id
            ORDER BY b.code ASC, f.floor_number ASC
            """
        ).fetchall()

        floor_util = []
        for fr in floor_rows:
            u_sqm = round(float(fr["usable_sqm"]), 2)
            a_sqm = round(float(fr["active_sqm"]), 2)
            rate = round((a_sqm / u_sqm) * 100.0, 2) if u_sqm > 0 else 0.0
            floor_util.append(
                {
                    "floor_id": int(fr["floor_id"]),
                    "building_name": str(fr["building_name"]),
                    "floor_label": str(fr["floor_label"]),
                    "room_count": int(fr["room_count"]),
                    "usable_sqm": u_sqm,
                    "active_sqm": a_sqm,
                    "utilization_pct": rate,
                }
            )

        return DashboardOverviewOut(
            campus_count=campus_cnt,
            building_count=bldg_cnt,
            floor_count=floor_cnt,
            room_count=len(rooms),
            total_gross_area_sqm=total_gross,
            total_usable_area_sqm=total_usable,
            occupied_usable_area_sqm=occupied_usable,
            vacant_usable_area_sqm=vacant_usable,
            overall_occupancy_rate_pct=occ_rate,
            total_workstations=total_ws,
            total_original_value=orig_val,
            total_net_book_value=net_val,
            pending_approval_count=pending_cnt,
            over_quota_dept_count=quotas.over_quota_department_count,
            status_breakdown=breakdown,
            floor_utilization=floor_util,
        )

    @app.get("/api/reports/rooms.csv")
    def export_rooms_reconciliation_csv(conn=Depends(get_db)) -> StreamingResponse:
        rows = conn.execute(
            """
            SELECT
                c.name AS campus_name,
                b.code AS building_code,
                b.name AS building_name,
                f.floor_label,
                r.room_code,
                r.room_name,
                r.room_type,
                r.ownership_type,
                r.certificate_no,
                r.status,
                COALESCE(d.name, '未分配') AS department_name,
                r.gross_area_sqm,
                r.usable_area_sqm,
                r.workstation_capacity,
                r.asset_original_value,
                r.accumulated_depreciation
            FROM rooms r
            JOIN floors f ON f.id = r.floor_id
            JOIN buildings b ON b.id = f.building_id
            JOIN campuses c ON c.id = b.campus_id
            LEFT JOIN departments d ON d.id = r.department_id
            ORDER BY b.code ASC, f.floor_number ASC, r.room_code ASC
            """
        ).fetchall()

        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(
            [
                "园区名称",
                "楼栋编码",
                "楼栋名称",
                "楼层",
                "房间号",
                "房间名称",
                "空间用途",
                "权属类型",
                "权属证号/合同号",
                "使用状态",
                "使用部门",
                "建筑面积(㎡)",
                "使用面积(㎡)",
                "核定工位数",
                "资产原值(元)",
                "累计折旧(元)",
                "资产净值(元)",
            ]
        )
        for r in rows:
            orig = float(r["asset_original_value"])
            dep = float(r["accumulated_depreciation"])
            net = round(max(0.0, orig - dep), 2)
            writer.writerow(
                [
                    r["campus_name"],
                    r["building_code"],
                    r["building_name"],
                    r["floor_label"],
                    r["room_code"],
                    r["room_name"],
                    r["room_type"],
                    r["ownership_type"],
                    r["certificate_no"],
                    r["status"],
                    r["department_name"],
                    f"{float(r['gross_area_sqm']):.2f}",
                    f"{float(r['usable_area_sqm']):.2f}",
                    int(r["workstation_capacity"]),
                    f"{orig:.2f}",
                    f"{dep:.2f}",
                    f"{net:.2f}",
                ]
            )

        data = buf.getvalue().encode("utf-8")
        return StreamingResponse(
            io.BytesIO(data),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="nebula_spatial_ledger_statement.csv"'
            },
        )

    @app.get("/api/reports/quotas.csv")
    def export_quotas_csv(conn=Depends(get_db)) -> StreamingResponse:
        depts = [dict(r) for r in conn.execute("SELECT * FROM departments").fetchall()]
        rooms = [dict(r) for r in conn.execute("SELECT * FROM rooms").fetchall()]
        summary = evaluate_department_quotas(depts, rooms)

        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(
            [
                "部门编码",
                "部门名称",
                "序列类别",
                "核定编制人数",
                "人均标准(㎡)",
                "公共辅房补贴(㎡)",
                "核定定额面积(㎡)",
                "实际占用使用面积(㎡)",
                "超缺差额(㎡)",
                "定额使用率(%)",
                "超标率(%)",
                "预警等级",
            ]
        )
        for item in summary.items:
            writer.writerow(
                [
                    item.department_code,
                    item.department_name,
                    item.category,
                    item.authorized_headcount,
                    f"{item.per_capita_quota_sqm:.2f}",
                    f"{item.shared_allowance_sqm:.2f}",
                    f"{item.standard_quota_sqm:.2f}",
                    f"{item.occupied_usable_area_sqm:.2f}",
                    f"{item.delta_sqm:.2f}",
                    f"{item.utilization_pct:.2f}",
                    f"{item.over_quota_rate_pct:.2f}",
                    item.alert_level,
                ]
            )

        data = buf.getvalue().encode("utf-8")
        return StreamingResponse(
            io.BytesIO(data),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="nebula_department_quota_report.csv"'
            },
        )

    register_v2_routes(app, get_db, get_actor_context)
    register_checkout_routes(app, get_db)
    register_equipment_checkout_routes(app, get_db, app.state.qr_auth)
    register_equipment_reservation_routes(app, get_db, app.state.qr_auth)
    register_maintenance_order_routes(app, get_db)
    register_maintenance_calendar_routes(app, get_db, app.state.qr_auth)
    register_asset_label_routes(app, get_db, app.state.qr_auth)
    register_maintenance_history_routes(app, get_db, app.state.qr_auth)
    register_floorplan_routes(app, get_db)
    register_floorplan_map_routes(app, get_db)
    register_repair_request_routes(app, get_db, app.state.qr_auth)
    register_room_move_routes(app, get_db, get_actor_context, app.state.qr_auth)
    register_asset_model_routes(app, get_db, app.state.qr_auth)
    register_asset_quick_guide_routes(app, get_db, app.state.qr_auth)
    register_asset_original_file_routes(app, get_db, app.state.qr_auth)
    register_room_audit_routes(app, get_db, app.state.qr_auth)
    register_asset_warranty_routes(app, get_db, app.state.qr_auth)
    register_asset_depreciation_routes(app, get_db, app.state.qr_auth)
    register_room_inventory_routes(app, get_db)
    register_room_stocktake_routes(app, get_db)
    static_dir = Path(os.environ.get("SPATIAL_HUB_STATIC_DIR", BACKEND_ROOT.parent / "frontend" / "dist"))
    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")

    return app


app = create_app()
