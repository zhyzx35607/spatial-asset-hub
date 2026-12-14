"""SQLite schema management and connection helpers for SpatialAssetHub."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS campuses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    city_zone TEXT NOT NULL,
    address TEXT NOT NULL,
    land_area_sqm REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS buildings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campus_id INTEGER NOT NULL REFERENCES campuses(id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    structure_type TEXT NOT NULL,
    total_floors INTEGER NOT NULL,
    built_year INTEGER NOT NULL,
    gross_area_sqm REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS floors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    floor_number INTEGER NOT NULL,
    floor_label TEXT NOT NULL,
    elevation_m REAL NOT NULL DEFAULT 0,
    dxf_source_name TEXT,
    svg_view_box TEXT NOT NULL DEFAULT '0 0 1000 620',
    UNIQUE(building_id, floor_number)
);

CREATE TABLE IF NOT EXISTS floorplans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    floor_id INTEGER NOT NULL UNIQUE REFERENCES floors(id) ON DELETE CASCADE,
    image_name TEXT NOT NULL,
    image_mime TEXT NOT NULL,
    image_data BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS floorplan_pins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    floorplan_id INTEGER NOT NULL REFERENCES floorplans(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    x REAL NOT NULL CHECK (x >= 0 AND x <= 1),
    y REAL NOT NULL CHECK (y >= 0 AND y <= 1),
    UNIQUE(floorplan_id, asset_id)
);

CREATE TABLE IF NOT EXISTS departments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    authorized_headcount INTEGER NOT NULL,
    per_capita_quota_sqm REAL NOT NULL,
    shared_allowance_sqm REAL NOT NULL DEFAULT 0,
    cost_center TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    floor_id INTEGER NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
    room_code TEXT NOT NULL,
    room_name TEXT NOT NULL,
    room_type TEXT NOT NULL DEFAULT 'office',
    layer_name TEXT NOT NULL DEFAULT 'ROOM',
    gross_area_sqm REAL NOT NULL,
    usable_area_sqm REAL NOT NULL,
    ownership_type TEXT NOT NULL DEFAULT 'self_owned',
    certificate_no TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'vacant',
    department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    workstation_capacity INTEGER NOT NULL DEFAULT 0,
    asset_original_value REAL NOT NULL DEFAULT 0,
    accumulated_depreciation REAL NOT NULL DEFAULT 0,
    polygon_json TEXT NOT NULL DEFAULT '[]',
    svg_path TEXT NOT NULL DEFAULT '',
    centroid_x REAL NOT NULL DEFAULT 0,
    centroid_y REAL NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(floor_id, room_code)
);

CREATE TABLE IF NOT EXISTS utilization_history (
    day TEXT NOT NULL,
    floor_id INTEGER NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
    total REAL NOT NULL,
    active REAL NOT NULL,
    PRIMARY KEY (day, floor_id)
);

CREATE TABLE IF NOT EXISTS workflow_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_no TEXT NOT NULL UNIQUE,
    workflow_type TEXT NOT NULL,
    title TEXT NOT NULL,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    target_department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    applicant TEXT NOT NULL,
    approver TEXT,
    reason TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    workflow_no TEXT,
    action TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    actor TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    version_snapshot INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    diff_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkout_loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    borrower TEXT NOT NULL,
    checked_out_at TEXT NOT NULL,
    due_date TEXT NOT NULL,
    handoff_note TEXT NOT NULL DEFAULT '',
    returned_at TEXT,
    return_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS room_assets (
    asset_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    serial_number TEXT NOT NULL DEFAULT '',
    assigned_room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    condition_status TEXT NOT NULL DEFAULT 'normal',
    warranty_vendor TEXT NOT NULL DEFAULT '',
    warranty_start_date TEXT,
    warranty_expiry_date TEXT,
    purchase_date TEXT,
    asset_original_value REAL,
    useful_life_years INTEGER
);
CREATE TABLE IF NOT EXISTS asset_original_files (
    asset_id TEXT PRIMARY KEY REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    file_data BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_room_assets_assigned_room
    ON room_assets(assigned_room_id, asset_id);

CREATE TABLE IF NOT EXISTS asset_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL UNIQUE REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    model_path TEXT NOT NULL DEFAULT '',
    triangle_count INTEGER,
    thumbnail_png BLOB,
    preview_png BLOB,
    original BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS asset_model_dependencies (
    model_id INTEGER NOT NULL REFERENCES asset_models(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    file_data BLOB NOT NULL,
    PRIMARY KEY (model_id, path)
);

CREATE TABLE IF NOT EXISTS asset_quick_guides (
    asset_id TEXT PRIMARY KEY REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    instructions TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS asset_quick_guide_manuals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES asset_quick_guides(asset_id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    UNIQUE(asset_id, position)
);

CREATE TABLE IF NOT EXISTS maintenance_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    due_date TEXT NOT NULL,
    interval_days INTEGER NOT NULL DEFAULT 30,
    last_maintained_on TEXT,
    maintenance_note TEXT NOT NULL DEFAULT '',
    completion_note TEXT NOT NULL DEFAULT '',
    task TEXT NOT NULL,
    assignee TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'completed')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    completed_by TEXT,
    next_schedule_id INTEGER REFERENCES maintenance_schedules(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_maintenance_schedules_status_date
    ON maintenance_schedules(status, due_date, id);
CREATE INDEX IF NOT EXISTS idx_maintenance_schedules_asset
    ON maintenance_schedules(asset_id, due_date, id);

CREATE TABLE IF NOT EXISTS asset_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    source_room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    source_room_code TEXT NOT NULL,
    source_room_name TEXT NOT NULL,
    target_room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    target_room_code TEXT NOT NULL,
    target_room_name TEXT NOT NULL,
    moved_at TEXT NOT NULL,
    actor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_asset_movements_asset_time
    ON asset_movements(asset_id, moved_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS room_floorplan_maps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL UNIQUE REFERENCES rooms(id) ON DELETE CASCADE,
    image_name TEXT NOT NULL,
    image_mime TEXT NOT NULL,
    image_data BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS room_floorplan_map_pins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    map_id INTEGER NOT NULL REFERENCES room_floorplan_maps(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    x REAL NOT NULL CHECK (x >= 0 AND x <= 1),
    y REAL NOT NULL CHECK (y >= 0 AND y <= 1),
    UNIQUE(map_id, asset_id)
);

CREATE TABLE IF NOT EXISTS equipment_loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    borrower TEXT NOT NULL,
    handled_by TEXT NOT NULL DEFAULT '',
    contact_note TEXT NOT NULL DEFAULT '',
    checked_out_at TEXT NOT NULL,
    due_date TEXT NOT NULL,
    handoff_note TEXT NOT NULL DEFAULT '',
    returned_at TEXT,
    return_handled_by TEXT NOT NULL DEFAULT '',
    return_note TEXT NOT NULL DEFAULT '',
    due_date_updated_at TEXT,
    due_date_updated_by TEXT NOT NULL DEFAULT '',
    due_date_change_note TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_equipment_one_active_per_asset
    ON equipment_loans(asset_id) WHERE returned_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_equipment_due_date
    ON equipment_loans(due_date) WHERE returned_at IS NULL;

CREATE TABLE IF NOT EXISTS equipment_reservation_settings (
    asset_id TEXT PRIMARY KEY REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS equipment_reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    username TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    purpose TEXT NOT NULL,
    created_at TEXT NOT NULL,
    cancelled_at TEXT,
    cancelled_by TEXT,
    CHECK (starts_at < ends_at)
);
CREATE INDEX IF NOT EXISTS idx_equipment_reservations_asset_time
    ON equipment_reservations(asset_id, starts_at, ends_at)
    WHERE cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_equipment_reservations_user_start
    ON equipment_reservations(username, starts_at)
    WHERE cancelled_at IS NULL;

CREATE TABLE IF NOT EXISTS room_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'completed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_room_audits_one_active_per_room
    ON room_audits(room_id) WHERE status = 'in_progress';

CREATE TABLE IF NOT EXISTS room_audit_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id INTEGER NOT NULL REFERENCES room_audits(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL,
    expected_room_id INTEGER,
    asset_name TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    serial_number TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'found', 'not_found', 'unexpected')),
    observation TEXT NOT NULL DEFAULT '',
    UNIQUE(audit_id, asset_id)
);
CREATE INDEX IF NOT EXISTS idx_room_audit_entries_audit
    ON room_audit_entries(audit_id, id);

CREATE TABLE IF NOT EXISTS room_inventories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_type TEXT NOT NULL CHECK (scope_type IN ('room', 'floor')),
    room_id INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
    floor_id INTEGER REFERENCES floors(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'completed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    CHECK ((scope_type = 'room' AND room_id IS NOT NULL AND floor_id IS NULL)
        OR (scope_type = 'floor' AND floor_id IS NOT NULL AND room_id IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_room_inventories_active_room
    ON room_inventories(room_id) WHERE scope_type = 'room' AND status = 'in_progress';
CREATE UNIQUE INDEX IF NOT EXISTS idx_room_inventories_active_floor
    ON room_inventories(floor_id) WHERE scope_type = 'floor' AND status = 'in_progress';

CREATE TABLE IF NOT EXISTS room_inventory_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_id INTEGER NOT NULL REFERENCES room_inventories(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL,
    expected_room_id INTEGER,
    expected_room_code_snapshot TEXT NOT NULL DEFAULT '',
    expected_room_name_snapshot TEXT NOT NULL DEFAULT '',
    asset_name TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    serial_number TEXT NOT NULL DEFAULT '',
    is_expected INTEGER NOT NULL DEFAULT 1 CHECK (is_expected IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'found', 'not_found', 'location_mismatch')),
    observed_room_id INTEGER,
    observation TEXT NOT NULL DEFAULT '',
    UNIQUE(inventory_id, asset_id)
);
CREATE INDEX IF NOT EXISTS idx_room_inventory_entries_inventory
    ON room_inventory_entries(inventory_id, id);

CREATE TABLE IF NOT EXISTS maintenance_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL UNIQUE,
    asset_id TEXT NOT NULL,
    room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
    room_code TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    assignee TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'in_progress', 'completed')),
    actual_cost_cents INTEGER,
    completed_asset_status TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_maintenance_orders_room_status
    ON maintenance_orders(room_id, status, id DESC);
CREATE INDEX IF NOT EXISTS idx_maintenance_orders_assignee_status
    ON maintenance_orders(assignee, status, id DESC);

CREATE TABLE IF NOT EXISTS maintenance_order_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES maintenance_orders(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    content_type TEXT NOT NULL,
    image_data BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS maintenance_order_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES maintenance_orders(id) ON DELETE CASCADE,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 面向设备详情页的维修历史。维修工单用于跟踪处理中任务，历史表保存
-- 已完成的故障、处理结果和费用，便于按设备形成长期时间线。
CREATE TABLE IF NOT EXISTS maintenance_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    fault_description TEXT NOT NULL,
    maintenance_type TEXT NOT NULL DEFAULT 'repair',
    maintenance_date TEXT NOT NULL,
    handled_by TEXT NOT NULL DEFAULT '',
    resolution TEXT NOT NULL,
    cost_cents INTEGER NOT NULL DEFAULT 0 CHECK (cost_cents >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_maintenance_history_asset_date
    ON maintenance_history(asset_id, maintenance_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS repair_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
    submitted_room_id INTEGER,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'in_progress', 'completed')),
    handler_note TEXT NOT NULL DEFAULT '',
    submitted_by TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    handled_by TEXT,
    handled_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_repair_requests_asset
    ON repair_requests(asset_id, submitted_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_repair_requests_status
    ON repair_requests(status, submitted_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS repair_request_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL REFERENCES repair_requests(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'in_progress', 'completed')),
    note TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_repair_request_records_request
    ON repair_request_records(request_id, id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_checkout_one_active_per_room
    ON checkout_loans(room_id) WHERE returned_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_checkout_due_date
    ON checkout_loans(due_date) WHERE returned_at IS NULL;
"""


def create_connection(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    # Keep API readers available while a repair or other write transaction commits.
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.executescript(SCHEMA_SQL)
    asset_model_columns = {
        str(row["name"]) for row in conn.execute("PRAGMA table_info(asset_models)")
    }
    if "model_path" not in asset_model_columns:
        conn.execute(
            "ALTER TABLE asset_models ADD COLUMN model_path TEXT NOT NULL DEFAULT ''"
        )
    conn.execute(
        "UPDATE asset_models SET model_path = filename WHERE model_path = ''"
    )
    maintenance_schedule_columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(maintenance_schedules)")
    }
    for column, declaration in (
        ("interval_days", "INTEGER NOT NULL DEFAULT 30"),
        ("last_maintained_on", "TEXT"),
        ("maintenance_note", "TEXT NOT NULL DEFAULT ''"),
        ("completion_note", "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in maintenance_schedule_columns:
            conn.execute(
                f"ALTER TABLE maintenance_schedules ADD COLUMN {column} {declaration}"
            )
    maintenance_history_columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(maintenance_history)")
    }
    if "maintenance_type" not in maintenance_history_columns:
        conn.execute(
            "ALTER TABLE maintenance_history ADD COLUMN maintenance_type "
            "TEXT NOT NULL DEFAULT 'repair'"
        )
    if "handled_by" not in maintenance_history_columns:
        conn.execute(
            "ALTER TABLE maintenance_history ADD COLUMN handled_by "
            "TEXT NOT NULL DEFAULT ''"
        )
    conn.execute(
        "UPDATE maintenance_history SET handled_by = created_by WHERE handled_by = ''"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_maintenance_history_asset_type_date "
        "ON maintenance_history(asset_id, maintenance_type, maintenance_date DESC, id DESC)"
    )
    asset_columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(room_assets)")
    }
    for column, declaration in (
        ("warranty_vendor", "TEXT NOT NULL DEFAULT ''"),
        ("warranty_start_date", "TEXT"),
        ("warranty_expiry_date", "TEXT"),
        ("purchase_date", "TEXT"),
        ("asset_original_value", "REAL"),
        ("useful_life_years", "INTEGER"),
    ):
        if column not in asset_columns:
            conn.execute(f"ALTER TABLE room_assets ADD COLUMN {column} {declaration}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_room_assets_warranty_expiry "
        "ON room_assets(warranty_expiry_date)"
    )
    inventory_entry_columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(room_inventory_entries)")
    }
    if "expected_room_code_snapshot" not in inventory_entry_columns:
        conn.execute(
            "ALTER TABLE room_inventory_entries ADD COLUMN expected_room_code_snapshot TEXT NOT NULL DEFAULT ''"
        )
    if "expected_room_name_snapshot" not in inventory_entry_columns:
        conn.execute(
            "ALTER TABLE room_inventory_entries ADD COLUMN expected_room_name_snapshot TEXT NOT NULL DEFAULT ''"
        )
    conn.execute(
        """
        UPDATE room_inventory_entries
        SET expected_room_code_snapshot = COALESCE(
                (SELECT room_code FROM rooms WHERE id = expected_room_id), ''
            ),
            expected_room_name_snapshot = COALESCE(
                (SELECT room_name FROM rooms WHERE id = expected_room_id), ''
            )
        WHERE expected_room_code_snapshot = '' OR expected_room_name_snapshot = ''
        """
    )
    loan_columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(equipment_loans)")
    }
    if "handled_by" not in loan_columns:
        conn.execute(
            "ALTER TABLE equipment_loans ADD COLUMN handled_by TEXT NOT NULL DEFAULT ''"
        )
    for column, declaration in (
        ("return_handled_by", "TEXT NOT NULL DEFAULT ''"),
        ("contact_note", "TEXT NOT NULL DEFAULT ''"),
        ("due_date_updated_at", "TEXT"),
        ("due_date_updated_by", "TEXT NOT NULL DEFAULT ''"),
        ("due_date_change_note", "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in loan_columns:
            conn.execute(f"ALTER TABLE equipment_loans ADD COLUMN {column} {declaration}")
    pin_columns = {
        str(row["name"]): str(row["type"]).upper()
        for row in conn.execute("PRAGMA table_info(floorplan_pins)")
    }
    if pin_columns.get("asset_id") != "TEXT":
        # Keep every old room-level pin readable. Copy only rows whose room has one
        # catalog asset, since that is the only safe room-to-equipment association.
        conn.execute("ALTER TABLE floorplan_pins RENAME TO floorplan_room_pins")
        conn.execute(
            "ALTER TABLE floorplan_room_pins RENAME COLUMN asset_id TO room_id"
        )
        conn.execute(
            """CREATE TABLE floorplan_pins (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   floorplan_id INTEGER NOT NULL REFERENCES floorplans(id) ON DELETE CASCADE,
                   asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
                   x REAL NOT NULL CHECK (x >= 0 AND x <= 1),
                   y REAL NOT NULL CHECK (y >= 0 AND y <= 1),
                   UNIQUE(floorplan_id, asset_id)
               )"""
        )
        conn.execute(
            """INSERT INTO floorplan_pins (floorplan_id, asset_id, x, y)
               SELECT legacy.floorplan_id, assets.asset_id, legacy.x, legacy.y
               FROM floorplan_room_pins AS legacy
               JOIN room_assets AS assets ON assets.assigned_room_id = legacy.room_id
               GROUP BY legacy.id
               HAVING COUNT(*) = 1"""
        )
    conn.commit()


@contextmanager
def db_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = create_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def row_to_room_dict(row: sqlite3.Row) -> dict[str, Any]:
    original = float(row["asset_original_value"])
    depreciation = float(row["accumulated_depreciation"])
    return {
        "id": int(row["id"]),
        "floor_id": int(row["floor_id"]),
        "building_id": int(row["building_id"]),
        "campus_id": int(row["campus_id"]),
        "room_code": str(row["room_code"]),
        "room_name": str(row["room_name"]),
        "room_type": str(row["room_type"]),
        "layer_name": str(row["layer_name"]),
        "gross_area_sqm": float(row["gross_area_sqm"]),
        "usable_area_sqm": float(row["usable_area_sqm"]),
        "ownership_type": str(row["ownership_type"]),
        "certificate_no": str(row["certificate_no"]),
        "status": str(row["status"]),
        "department_id": int(row["department_id"]) if row["department_id"] is not None else None,
        "department_name": str(row["department_name"]) if row["department_name"] is not None else None,
        "workstation_capacity": int(row["workstation_capacity"]),
        "asset_original_value": original,
        "accumulated_depreciation": depreciation,
        "net_book_value": round(max(0.0, original - depreciation), 2),
        "polygon_json": json.loads(row["polygon_json"] or "[]"),
        "svg_path": str(row["svg_path"]),
        "centroid_x": float(row["centroid_x"]),
        "centroid_y": float(row["centroid_y"]),
        "version": int(row["version"]),
    }
