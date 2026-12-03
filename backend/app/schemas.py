"""Pydantic domain schemas and enums for SpatialAssetHub."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class Role(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    REQUESTER = "requester"
    AUDITOR = "auditor"


class OwnershipType(str, Enum):
    SELF_OWNED = "self_owned"
    LEASED_IN = "leased_in"
    SHARED_EQUITY = "shared_equity"


class RoomStatus(str, Enum):
    VACANT = "vacant"
    OCCUPIED = "occupied"
    RESERVED = "reserved"
    MAINTENANCE = "maintenance"
    LEASED_OUT = "leased_out"
    RETIRED = "retired"


class WorkflowType(str, Enum):
    OWNERSHIP_REGISTRATION = "ownership_registration"
    SPACE_CONFIGURATION = "space_configuration"
    USAGE_ALLOCATION = "usage_allocation"
    MAINTENANCE_ORDER = "maintenance_order"
    ASSET_DISPOSAL = "asset_disposal"


class WorkflowStatus(str, Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"


class Point2D(BaseModel):
    x: float
    y: float


class ParsedDxfRoom(BaseModel):
    index: int
    room_code: str
    room_name: str
    layer: str
    vertices: list[Point2D]
    gross_area_sqm: float
    usable_area_sqm: float
    centroid: Point2D
    svg_points: str
    svg_path: str
    label_matched: bool


class DxfFeature(BaseModel):
    kind: str
    layer: str
    vertices: list[Point2D]
    label: str | None = None


class DxfParseResult(BaseModel):
    features: list[DxfFeature] = Field(default_factory=list)
    view_box: str
    bounds: dict[str, float]
    scale_to_meter: float
    units: str = "unitless"
    total_gross_area_sqm: float
    total_usable_area_sqm: float
    unmatched_labels: list[str]
    warnings: list[str]
    rooms: list[ParsedDxfRoom]


class CampusOut(BaseModel):
    id: int
    code: str
    name: str
    city_zone: str
    address: str
    land_area_sqm: float


class BuildingOut(BaseModel):
    id: int
    campus_id: int
    code: str
    name: str
    structure_type: str
    total_floors: int
    built_year: int
    gross_area_sqm: float


class FloorOut(BaseModel):
    id: int
    building_id: int
    building_code: str
    building_name: str
    floor_number: int
    floor_label: str
    elevation_m: float
    dxf_source_name: Optional[str] = None
    svg_view_box: str
    room_count: int = 0
    total_usable_area_sqm: float = 0.0


class DepartmentOut(BaseModel):
    id: int
    code: str
    name: str
    category: str
    authorized_headcount: int
    per_capita_quota_sqm: float
    shared_allowance_sqm: float
    cost_center: str


class RoomOut(BaseModel):
    id: int
    floor_id: int
    building_id: int
    campus_id: int
    room_code: str
    room_name: str
    room_type: str
    layer_name: str
    gross_area_sqm: float
    usable_area_sqm: float
    ownership_type: OwnershipType
    certificate_no: str
    status: RoomStatus
    department_id: Optional[int] = None
    department_name: Optional[str] = None
    workstation_capacity: int
    asset_original_value: float
    accumulated_depreciation: float
    net_book_value: float
    polygon_json: list[dict[str, float]]
    svg_path: str
    centroid_x: float
    centroid_y: float
    version: int
    availability: str = "available"
    current_holder: Optional[str] = None
    checkout_due_date: Optional[str] = None
    due_status: Optional[str] = None


class DepartmentQuotaItem(BaseModel):
    department_id: int
    department_code: str
    department_name: str
    category: str
    authorized_headcount: int
    per_capita_quota_sqm: float
    shared_allowance_sqm: float
    standard_quota_sqm: float
    occupied_usable_area_sqm: float
    occupied_gross_area_sqm: float
    assigned_room_count: int
    workstation_count: int
    delta_sqm: float
    utilization_pct: float
    over_quota_rate_pct: float
    alert_level: str


class QuotaSummaryOut(BaseModel):
    total_standard_quota_sqm: float
    total_occupied_usable_sqm: float
    over_quota_department_count: int
    warning_department_count: int
    compliant_department_count: int
    items: list[DepartmentQuotaItem]


class WorkflowCreateRequest(BaseModel):
    workflow_type: WorkflowType
    title: str = Field(..., min_length=2, max_length=160)
    room_id: int
    target_department_id: Optional[int] = None
    applicant: str = Field(default="alex.chen", min_length=2, max_length=64)
    reason: str = Field(default="", max_length=800)
    payload: dict[str, Any] = Field(default_factory=dict)
    auto_submit: bool = False


class WorkflowTransitionRequest(BaseModel):
    action: str = Field(..., pattern="^(submit|approve|reject|execute)$")
    expected_version: int = Field(..., ge=1)
    comment: str = Field(default="", max_length=500)


class AuditLogOut(BaseModel):
    id: int
    entity_type: str
    entity_id: int
    workflow_no: Optional[str] = None
    action: str
    from_status: Optional[str] = None
    to_status: Optional[str] = None
    actor: str
    actor_role: str
    version_snapshot: int
    comment: str
    diff_json: dict[str, Any]
    created_at: str


class WorkflowOrderOut(BaseModel):
    id: int
    workflow_no: str
    workflow_type: WorkflowType
    title: str
    room_id: int
    room_code: str
    room_name: str
    target_department_id: Optional[int] = None
    target_department_name: Optional[str] = None
    status: WorkflowStatus
    applicant: str
    approver: Optional[str] = None
    reason: str
    payload: dict[str, Any]
    version: int
    created_at: str
    updated_at: str


class DxfImportRequest(BaseModel):
    dxf_content: str = Field(..., min_length=10)
    source_name: str = Field(default="uploaded_floorplan.dxf")
    scale_to_meter: float = Field(default=1.0, gt=0.0)
    usable_ratio: float = Field(default=0.82, gt=0.1, le=1.0)
    replace_existing: bool = False
    default_ownership: OwnershipType = OwnershipType.SELF_OWNED


class DashboardOverviewOut(BaseModel):
    campus_count: int
    building_count: int
    floor_count: int
    room_count: int
    total_gross_area_sqm: float
    total_usable_area_sqm: float
    occupied_usable_area_sqm: float
    vacant_usable_area_sqm: float
    overall_occupancy_rate_pct: float
    total_workstations: int
    total_original_value: float
    total_net_book_value: float
    pending_approval_count: int
    over_quota_dept_count: int
    status_breakdown: dict[str, int]
    floor_utilization: list[dict[str, Any]]
