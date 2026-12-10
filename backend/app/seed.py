"""Synthetic Campus Floorplan DXF Generator & Demo Ledger Seeder.

Generates 100% synthetic demo data for **星云科创园 (Nebula Tech Park)**:
- Building A: `A栋研发中心` (1F, 2F, 3F)
- Building B: `B栋实验楼` (1F, 2F)
- Standard ASCII `.dxf` floorplan files stored in `sample_data/` and parsed through `dxf_parser.py`
  so every demo room's area, centroid, and SVG polygon path is genuinely computed by the CAD engine!
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .dxf_parser import parse_dxf_floorplan
from .schemas import (
    OwnershipType,
    Role,
    RoomStatus,
    WorkflowCreateRequest,
    WorkflowTransitionRequest,
    WorkflowType,
)
from .workflows import create_workflow_order, transition_workflow_order


def build_ascii_dxf(
    rooms_spec: list[tuple[str, str, list[tuple[float, float]]]],
    outline: tuple[float, float, float, float] = (0.0, 0.0, 48.0, 24.0),
) -> str:
    """Build a valid standard AutoCAD ASCII DXF string from room polygons and inner labels."""
    lines: list[str] = [
        "0",
        "SECTION",
        "2",
        "HEADER",
        "9",
        "$INSUNITS",
        "70",
        "6",
        "0",
        "ENDSEC",
        "0",
        "SECTION",
        "2",
        "ENTITIES",
    ]

    ox0, oy0, ox1, oy1 = outline
    lines.extend(
        [
            "0",
            "LWPOLYLINE",
            "8",
            "OUTLINE",
            "90",
            "4",
            "70",
            "1",
            "10",
            f"{ox0}",
            "20",
            f"{oy0}",
            "10",
            f"{ox1}",
            "20",
            f"{oy0}",
            "10",
            f"{ox1}",
            "20",
            f"{oy1}",
            "10",
            f"{ox0}",
            "20",
            f"{oy1}",
        ]
    )

    for layer, label, pts in rooms_spec:
        lines.extend(
            [
                "0",
                "LWPOLYLINE",
                "8",
                layer,
                "90",
                str(len(pts)),
                "70",
                "1",
            ]
        )
        for px, py in pts:
            lines.extend(["10", f"{px}", "20", f"{py}"])

        cx = round(sum(p[0] for p in pts) / len(pts), 2)
        cy = round(sum(p[1] for p in pts) / len(pts), 2)
        lines.extend(
            [
                "0",
                "TEXT",
                "8",
                "ROOM_LABEL",
                "10",
                f"{cx}",
                "20",
                f"{cy}",
                "40",
                "0.8",
                "1",
                label,
            ]
        )

    lines.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(lines) + "\n"


FLOOR_DXF_SPECS: dict[str, dict[str, Any]] = {
    "nebula_a_1f.dxf": {
        "building_code": "BLD-A",
        "floor_number": 1,
        "floor_label": "1F 创新展示与公共服务层",
        "elevation_m": 0.0,
        "rooms": [
            ("LOBBY", "A101 星云数字展厅", [(0, 14), (18, 14), (18, 24), (0, 24)]),
            ("OFFICE", "A102 园区综合服务中心", [(18, 14), (32, 14), (32, 24), (18, 24)]),
            ("MEETING", "A103 路演报告厅", [(32, 14), (48, 14), (48, 24), (32, 24)]),
            ("CORRIDOR", "A100 一层主走廊", [(0, 10), (48, 10), (48, 14), (0, 14)]),
            ("LAB", "A105 边缘计算联调室", [(0, 0), (16, 0), (16, 10), (0, 10)]),
            ("RETAIL", "A106 创客咖啡与轻食吧", [(16, 0), (30, 0), (30, 10), (16, 10)]),
            ("UTILITY", "A107 智能配电与环控机房", [(30, 0), (48, 0), (48, 10), (30, 10)]),
        ],
    },
    "nebula_a_2f.dxf": {
        "building_code": "BLD-A",
        "floor_number": 2,
        "floor_label": "2F 核心研发与平台工程层",
        "elevation_m": 4.5,
        "rooms": [
            ("OFFICE", "A201 核心研发一部工位区", [(0, 14), (22, 14), (22, 24), (0, 24)]),
            ("OFFICE", "A202 核心研发二部工位区", [(22, 14), (38, 14), (38, 24), (22, 24)]),
            ("MEETING", "A203 敏捷评审会议室", [(38, 14), (48, 14), (48, 24), (38, 24)]),
            ("CORRIDOR", "A200 二层协作连廊", [(0, 10), (48, 10), (48, 14), (0, 14)]),
            ("OFFICE", "A205 平台工程SRE作战室", [(0, 0), (20, 0), (20, 10), (0, 10)]),
            ("OFFICE", "A206 云原生架构组办公区", [(20, 0), (36, 0), (36, 10), (20, 10)]),
            ("LOUNGE", "A207 静音电话亭与茶水间", [(36, 0), (48, 0), (48, 10), (36, 10)]),
        ],
    },
    "nebula_a_3f.dxf": {
        "building_code": "BLD-A",
        "floor_number": 3,
        "floor_label": "3F AI大模型与产品设计层",
        "elevation_m": 9.0,
        "rooms": [
            ("LAB", "A301 多模态AI训练实验室", [(0, 14), (24, 14), (24, 24), (0, 24)]),
            ("LAB", "A302 具身智能算法评测室", [(24, 14), (40, 14), (40, 24), (24, 24)]),
            ("MEETING", "A303 学术研讨室", [(40, 14), (48, 14), (48, 24), (40, 24)]),
            ("CORRIDOR", "A300 三层空中走廊", [(0, 10), (48, 10), (48, 14), (0, 14)]),
            ("OFFICE", "A305 智能体验设计工坊", [(0, 0), (18, 0), (18, 10), (0, 10)]),
            ("OFFICE", "A306 预留弹性扩编空间", [(18, 0), (34, 0), (34, 10), (18, 10)]),
            ("OFFICE", "A307 战略孵化项目室", [(34, 0), (48, 0), (48, 10), (34, 10)]),
        ],
    },
    "nebula_b_1f.dxf": {
        "building_code": "BLD-B",
        "floor_number": 1,
        "floor_label": "1F 硬件中试与精密测试层",
        "elevation_m": 0.0,
        "rooms": [
            ("LAB", "B101 光学传感标定暗室", [(0, 13), (20, 13), (20, 24), (0, 24)]),
            ("LAB", "B102 高低温可靠性实验室", [(20, 13), (36, 13), (36, 24), (20, 24)]),
            ("STORAGE", "B103 精密仪器暂存库", [(36, 13), (48, 13), (48, 24), (36, 24)]),
            ("CORRIDOR", "B100 实验楼防静电通道", [(0, 9), (48, 9), (48, 13), (0, 13)]),
            ("LAB", "B105 机器人动力学测试场", [(0, 0), (26, 0), (26, 9), (0, 9)]),
            ("UTILITY", "B106 空调新风检修间", [(26, 0), (38, 0), (38, 9), (26, 9)]),
            ("VACANT", "B107 待招租联合实验单元", [(38, 0), (48, 0), (48, 9), (38, 9)]),
        ],
    },
    "nebula_b_2f.dxf": {
        "building_code": "BLD-B",
        "floor_number": 2,
        "floor_label": "2F 芯片验证与生态合作层",
        "elevation_m": 4.8,
        "rooms": [
            ("LAB", "B201 异构算力验证实验室", [(0, 13), (22, 13), (22, 24), (0, 24)]),
            ("OFFICE", "B202 平台工程硬件支持组", [(22, 13), (38, 13), (38, 24), (22, 24)]),
            ("MEETING", "B203 生态伙伴洽谈室", [(38, 13), (48, 13), (48, 24), (38, 24)]),
            ("CORRIDOR", "B200 二层洁净走廊", [(0, 9), (48, 9), (48, 13), (0, 13)]),
            ("OFFICE", "B205 外部联合创新租户舱", [(0, 0), (20, 0), (20, 9), (0, 9)]),
            ("OFFICE", "B206 研发测试备用工位区", [(20, 0), (36, 0), (36, 9), (20, 9)]),
            ("ARCHIVE", "B207 封存旧设备库房", [(36, 0), (48, 0), (48, 9), (36, 9)]),
        ],
    },
}


# Room metadata enrichment keyed by room_code:
# (room_type, status, dept_code_or_none, ownership_type, workstations, orig_value)
ROOM_METADATA: dict[str, tuple[str, str, str | None, str, int, float]] = {
    "A101": ("exhibition", RoomStatus.OCCUPIED.value, "DEPT-OPS", OwnershipType.SELF_OWNED.value, 8, 980000.0),
    "A102": ("service", RoomStatus.OCCUPIED.value, "DEPT-OPS", OwnershipType.SELF_OWNED.value, 16, 720000.0),
    "A103": ("auditorium", RoomStatus.OCCUPIED.value, "DEPT-OPS", OwnershipType.SELF_OWNED.value, 60, 1150000.0),
    "A100": ("corridor", RoomStatus.OCCUPIED.value, None, OwnershipType.SELF_OWNED.value, 0, 320000.0),
    "A105": ("lab", RoomStatus.OCCUPIED.value, "DEPT-PE", OwnershipType.SELF_OWNED.value, 18, 940000.0),
    "A106": ("commercial", RoomStatus.LEASED_OUT.value, None, OwnershipType.SELF_OWNED.value, 12, 680000.0),
    "A107": ("utility", RoomStatus.OCCUPIED.value, "DEPT-OPS", OwnershipType.SELF_OWNED.value, 2, 860000.0),
    "A201": ("office", RoomStatus.OCCUPIED.value, "DEPT-RD", OwnershipType.SELF_OWNED.value, 36, 1350000.0),
    "A202": ("office", RoomStatus.OCCUPIED.value, "DEPT-RD", OwnershipType.SELF_OWNED.value, 28, 1020000.0),
    "A203": ("meeting", RoomStatus.OCCUPIED.value, "DEPT-RD", OwnershipType.SELF_OWNED.value, 14, 520000.0),
    "A200": ("corridor", RoomStatus.OCCUPIED.value, None, OwnershipType.SELF_OWNED.value, 0, 310000.0),
    "A205": ("office", RoomStatus.OCCUPIED.value, "DEPT-PE", OwnershipType.SELF_OWNED.value, 26, 1100000.0),
    "A206": ("office", RoomStatus.OCCUPIED.value, "DEPT-PE", OwnershipType.SELF_OWNED.value, 22, 920000.0),
    "A207": ("pantry", RoomStatus.OCCUPIED.value, "DEPT-OPS", OwnershipType.SELF_OWNED.value, 6, 410000.0),
    "A301": ("lab", RoomStatus.OCCUPIED.value, "DEPT-AI", OwnershipType.SELF_OWNED.value, 28, 1850000.0),
    "A302": ("lab", RoomStatus.OCCUPIED.value, "DEPT-AI", OwnershipType.SELF_OWNED.value, 20, 1420000.0),
    "A303": ("meeting", RoomStatus.OCCUPIED.value, "DEPT-AI", OwnershipType.SELF_OWNED.value, 12, 460000.0),
    "A300": ("corridor", RoomStatus.OCCUPIED.value, None, OwnershipType.SELF_OWNED.value, 0, 310000.0),
    "A305": ("office", RoomStatus.OCCUPIED.value, "DEPT-UX", OwnershipType.SELF_OWNED.value, 24, 880000.0),
    "A306": ("office", RoomStatus.VACANT.value, None, OwnershipType.SELF_OWNED.value, 24, 860000.0),
    "A307": ("office", RoomStatus.RESERVED.value, "DEPT-AI", OwnershipType.SHARED_EQUITY.value, 16, 780000.0),
    "B101": ("lab", RoomStatus.OCCUPIED.value, "DEPT-HW", OwnershipType.LEASED_IN.value, 12, 1560000.0),
    "B102": ("lab", RoomStatus.OCCUPIED.value, "DEPT-HW", OwnershipType.LEASED_IN.value, 10, 1340000.0),
    "B103": ("storage", RoomStatus.OCCUPIED.value, "DEPT-HW", OwnershipType.LEASED_IN.value, 4, 540000.0),
    "B100": ("corridor", RoomStatus.OCCUPIED.value, None, OwnershipType.LEASED_IN.value, 0, 290000.0),
    "B105": ("lab", RoomStatus.OCCUPIED.value, "DEPT-AI", OwnershipType.LEASED_IN.value, 16, 1680000.0),
    "B106": ("utility", RoomStatus.MAINTENANCE.value, "DEPT-OPS", OwnershipType.LEASED_IN.value, 2, 620000.0),
    "B107": ("lab", RoomStatus.VACANT.value, None, OwnershipType.LEASED_IN.value, 10, 580000.0),
    "B201": ("lab", RoomStatus.OCCUPIED.value, "DEPT-AI", OwnershipType.LEASED_IN.value, 20, 1740000.0),
    "B202": ("office", RoomStatus.OCCUPIED.value, "DEPT-PE", OwnershipType.LEASED_IN.value, 20, 890000.0),
    "B203": ("meeting", RoomStatus.OCCUPIED.value, "DEPT-UX", OwnershipType.LEASED_IN.value, 12, 480000.0),
    "B200": ("corridor", RoomStatus.OCCUPIED.value, None, OwnershipType.LEASED_IN.value, 0, 290000.0),
    "B205": ("office", RoomStatus.LEASED_OUT.value, None, OwnershipType.SHARED_EQUITY.value, 18, 820000.0),
    "B206": ("office", RoomStatus.VACANT.value, None, OwnershipType.LEASED_IN.value, 20, 760000.0),
    "B207": ("storage", RoomStatus.RETIRED.value, None, OwnershipType.LEASED_IN.value, 0, 390000.0),
}


def ensure_sample_dxf_files(sample_dir: Path) -> dict[str, str]:
    """Write standard ASCII `.dxf` sample files to `sample_dir` if absent and return contents."""
    sample_dir.mkdir(parents=True, exist_ok=True)
    contents: dict[str, str] = {}
    for filename, spec in FLOOR_DXF_SPECS.items():
        content = build_ascii_dxf(spec["rooms"])
        target = sample_dir / filename
        if not target.exists():
            target.write_text(content, encoding="utf-8")
        contents[filename] = content
    return contents


def _seed_room_assets(conn: sqlite3.Connection) -> None:
    rooms = {
        str(row["room_code"]): int(row["id"])
        for row in conn.execute("SELECT id, room_code FROM rooms WHERE room_code IN ('A105', 'A102', 'STK-101')")
    }
    if not {"A105", "A102"}.issubset(rooms):
        return
    if "STK-101" not in rooms:
        a105_floor_id = conn.execute(
            "SELECT floor_id FROM rooms WHERE id = ?", (rooms["A105"],)
        ).fetchone()["floor_id"]
        cursor = conn.execute(
            """
            INSERT INTO rooms (
                floor_id, room_code, room_name, room_type, layer_name,
                gross_area_sqm, usable_area_sqm, ownership_type, certificate_no,
                status, workstation_capacity
            ) VALUES (?, 'STK-101', '房间盘点演示间', 'office', 'STOCKTAKE_SAMPLE',
                      36, 32, 'self_owned', 'SAMPLE-STK-101', 'vacant', 5)
            """,
            (a105_floor_id,),
        )
        rooms["STK-101"] = int(cursor.lastrowid)
    conn.executemany(
        """
        INSERT OR IGNORE INTO room_assets (asset_id, name, asset_type, serial_number, assigned_room_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            ("EQ-A105-001", "Edge AI Workstation", "Workstation", "NEB-EQ-2501", rooms["A105"]),
            ("EQ-A105-002", "Thermal Inspection Camera", "Thermal camera", "NEB-EQ-2502", rooms["A105"]),
            ("EQ-A102-001", "Portable Calibration Tablet", "Tablet", "NEB-EQ-2417", rooms["A102"]),
            ("EQ-STK-101-001", "研发工作站", "工作站", "STK-SN-001", rooms["STK-101"]),
            ("EQ-STK-101-002", "热成像巡检仪", "热成像仪", "STK-SN-002", rooms["STK-101"]),
            ("EQ-STK-101-003", "便携校准平板", "平板电脑", "STK-SN-003", rooms["STK-101"]),
            ("EQ-STK-101-004", "网络分析仪", "网络仪器", "STK-SN-004", rooms["STK-101"]),
            ("EQ-STK-101-005", "移动投影设备", "投影仪", "STK-SN-005", rooms["STK-101"]),
        ],
    )

    # Keep the stocktake room useful on first launch while preserving any later
    # user-managed history. The reservation demo relies on asset 005 staying free.
    now = datetime.now(UTC).replace(microsecond=0)
    loan_asset_id = "EQ-STK-101-002"
    if not conn.execute(
        "SELECT 1 FROM equipment_loans WHERE asset_id = ? LIMIT 1", (loan_asset_id,)
    ).fetchone():
        conn.execute(
            """
            INSERT INTO equipment_loans (
                asset_id, borrower, handled_by, checked_out_at, due_date, handoff_note
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                loan_asset_id,
                "示例巡检组",
                "园区设备管理员",
                now.isoformat(),
                (now.date() + timedelta(days=2)).isoformat(),
                "房间盘点演示：热成像巡检仪外借检查",
            ),
        )

    maintenance_asset_id = "EQ-STK-101-004"
    if not conn.execute(
        "SELECT 1 FROM maintenance_orders WHERE asset_id = ? LIMIT 1",
        (maintenance_asset_id,),
    ).fetchone():
        timestamp = now.isoformat()
        conn.execute(
            """
            INSERT INTO maintenance_orders (
                order_no, asset_id, room_id, room_code, description, discovered_at,
                assignee, status, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (
                "MO-STK-101-004-DEMO",
                maintenance_asset_id,
                rooms["STK-101"],
                "STK-101",
                "网络分析仪端口需要清洁并复测",
                timestamp,
                "园区维修组",
                "系统演示数据",
                timestamp,
                timestamp,
            ),
        )


def seed_demo_data(conn: sqlite3.Connection, sample_dir: Path | None = None) -> None:
    """Populate Nebula Tech Park synthetic ledger if database is empty."""
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM campuses").fetchone()["cnt"]
    if int(existing) > 0:
        _seed_room_assets(conn)
        return

    if sample_dir is not None:
        dxf_contents = ensure_sample_dxf_files(sample_dir)
    else:
        dxf_contents = {
            fname: build_ascii_dxf(spec["rooms"]) for fname, spec in FLOOR_DXF_SPECS.items()
        }

    cur = conn.execute(
        """
        INSERT INTO campuses (code, name, city_zone, address, land_area_sqm)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            "CMP-NEBULA",
            "星云科创园 Nebula Tech Park",
            "星云高新数字产业带",
            "科创大道 88 号星云园区",
            28500.0,
        ),
    )
    campus_id = int(cur.lastrowid)

    buildings_data = [
        ("BLD-A", "A栋研发中心", "钢框架-玻璃幕墙结构", 3, 2022, 3456.0),
        ("BLD-B", "B栋实验楼", "装配式钢筋混凝土结构", 2, 2023, 2304.0),
    ]
    building_ids: dict[str, int] = {}
    for b_code, b_name, struct_type, floors_cnt, year, gross in buildings_data:
        b_cur = conn.execute(
            """
            INSERT INTO buildings (campus_id, code, name, structure_type, total_floors, built_year, gross_area_sqm)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (campus_id, b_code, b_name, struct_type, floors_cnt, year, gross),
        )
        building_ids[b_code] = int(b_cur.lastrowid)

    # Note: DEPT-AI intentionally occupies ~905 sqm usable while quota is 620 sqm (over_quota / critical demo!)
    # DEPT-RD occupies ~393.6 sqm usable while quota is 410 sqm (~96%, warning level!)
    departments_data = [
        ("DEPT-RD", "核心研发部", "研发序列", 40, 9.0, 50.0, "CC-1010"),
        ("DEPT-PE", "平台工程部", "基础架构", 52, 9.0, 80.0, "CC-1020"),
        ("DEPT-AI", "AI实验室", "前沿研究", 45, 11.0, 125.0, "CC-1030"),
        ("DEPT-UX", "体验与产品设计部", "产品设计", 26, 8.5, 40.0, "CC-1040"),
        ("DEPT-HW", "智能硬件中试部", "工程实验", 28, 12.0, 110.0, "CC-1050"),
        ("DEPT-OPS", "园区综合运营部", "公共服务", 38, 10.0, 260.0, "CC-1090"),
    ]
    dept_ids: dict[str, int] = {}
    for d_code, d_name, cat, hc, pc_quota, allowance, cc in departments_data:
        d_cur = conn.execute(
            """
            INSERT INTO departments (
                code, name, category, authorized_headcount,
                per_capita_quota_sqm, shared_allowance_sqm, cost_center
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (d_code, d_name, cat, hc, pc_quota, allowance, cc),
        )
        dept_ids[d_code] = int(d_cur.lastrowid)

    room_id_by_code: dict[str, int] = {}

    for dxf_name, spec in FLOOR_DXF_SPECS.items():
        parsed = parse_dxf_floorplan(dxf_contents[dxf_name], scale_to_meter=1.0, usable_ratio=0.82)
        b_id = building_ids[spec["building_code"]]
        f_cur = conn.execute(
            """
            INSERT INTO floors (building_id, floor_number, floor_label, elevation_m, dxf_source_name, svg_view_box)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                b_id,
                spec["floor_number"],
                spec["floor_label"],
                spec["elevation_m"],
                dxf_name,
                parsed.view_box,
            ),
        )
        floor_id = int(f_cur.lastrowid)

        for idx, parsed_room in enumerate(parsed.rooms, start=1):
            meta = ROOM_METADATA.get(
                parsed_room.room_code,
                ("office", RoomStatus.VACANT.value, None, OwnershipType.SELF_OWNED.value, 10, 500000.0),
            )
            r_type, r_status, dept_code, own_type, workstations, orig_val = meta
            dept_id = dept_ids[dept_code] if dept_code else None
            cert_no = (
                f"CERT-NEB-{spec['building_code'][-1]}{spec['floor_number']}{idx:02d}"
                if own_type != OwnershipType.LEASED_IN.value
                else f"LEASE-NEB-2025-{idx:03d}"
            )
            depreciation = round(orig_val * 0.16, 2)

            r_cur = conn.execute(
                """
                INSERT INTO rooms (
                    floor_id, room_code, room_name, room_type, layer_name,
                    gross_area_sqm, usable_area_sqm, ownership_type, certificate_no,
                    status, department_id, workstation_capacity,
                    asset_original_value, accumulated_depreciation,
                    polygon_json, svg_path, centroid_x, centroid_y, version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    floor_id,
                    parsed_room.room_code,
                    parsed_room.room_name,
                    r_type,
                    parsed_room.layer,
                    parsed_room.gross_area_sqm,
                    parsed_room.usable_area_sqm,
                    own_type,
                    cert_no,
                    r_status,
                    dept_id,
                    workstations,
                    orig_val,
                    depreciation,
                    json.dumps([p.model_dump() for p in parsed_room.vertices]),
                    parsed_room.svg_path,
                    parsed_room.centroid.x,
                    parsed_room.centroid.y,
                ),
            )
            room_id_by_code[parsed_room.room_code] = int(r_cur.lastrowid)

    _seed_room_assets(conn)

    # Seed 5 representative lifecycle workflow orders across statuses
    create_workflow_order(
        conn,
        WorkflowCreateRequest(
            workflow_type=WorkflowType.USAGE_ALLOCATION,
            title="A306 预留空间申请调配给核心研发部扩编组",
            room_id=room_id_by_code["A306"],
            target_department_id=dept_ids["DEPT-RD"],
            applicant="lin.wei",
            reason="Q4 云原生编译器研发专项新增 18 名工程师，申请启用 A306 弹性办公区。",
            payload={"allocation_mode": "assign", "workstation_capacity": 24},
            auto_submit=True,
        ),
        actor="lin.wei",
        actor_role=Role.REQUESTER,
    )

    wf2 = create_workflow_order(
        conn,
        WorkflowCreateRequest(
            workflow_type=WorkflowType.MAINTENANCE_ORDER,
            title="B106 空调新风检修间精密恒温机组维保",
            room_id=room_id_by_code["B106"],
            target_department_id=dept_ids["DEPT-OPS"],
            applicant="zhou.ming",
            reason="新风压差传感器告警，需更换滤网模组与变频驱动板。",
            payload={"maintenance_stage": "in_maintenance", "estimated_cost": 18500},
            auto_submit=True,
        ),
        actor="zhou.ming",
        actor_role=Role.REQUESTER,
    )
    transition_workflow_order(
        conn,
        wf2.id,
        WorkflowTransitionRequest(
            action="approve",
            expected_version=wf2.version,
            comment="同意维保预算，安排周末窗口期施工。",
        ),
        actor="director.su",
        actor_role=Role.MANAGER,
    )

    wf3 = create_workflow_order(
        conn,
        WorkflowCreateRequest(
            workflow_type=WorkflowType.OWNERSHIP_REGISTRATION,
            title="A307 战略孵化项目室共有产权不动产证号更新",
            room_id=room_id_by_code["A307"],
            applicant="tang.yue",
            reason="星云科创基金联合孵化协议完成备案，补充共有产权登记编号。",
            payload={
                "ownership_type": OwnershipType.SHARED_EQUITY.value,
                "certificate_no": "CERT-NEB-SHARED-2026-009",
                "asset_original_value": 815000.0,
            },
            auto_submit=True,
        ),
        actor="tang.yue",
        actor_role=Role.MANAGER,
    )
    wf3_approved = transition_workflow_order(
        conn,
        wf3.id,
        WorkflowTransitionRequest(
            action="approve",
            expected_version=wf3.version,
            comment="产权登记材料核验无误，准予入账。",
        ),
        actor="admin.root",
        actor_role=Role.ADMIN,
    )
    transition_workflow_order(
        conn,
        wf3.id,
        WorkflowTransitionRequest(
            action="execute",
            expected_version=wf3_approved.version,
            comment="已同步更新空间资产台账权属与原值。",
        ),
        actor="admin.root",
        actor_role=Role.ADMIN,
    )

    create_workflow_order(
        conn,
        WorkflowCreateRequest(
            workflow_type=WorkflowType.SPACE_CONFIGURATION,
            title="B107 待招租单元改造为具身传感器联调室配置核定",
            room_id=room_id_by_code["B107"],
            target_department_id=dept_ids["DEPT-HW"],
            applicant="he.qian",
            reason="拟增加防静电地坪与 12 个测试工位配置标准。",
            payload={"room_type": "lab", "workstation_capacity": 12, "reserve_space": True},
            auto_submit=False,
        ),
        actor="he.qian",
        actor_role=Role.REQUESTER,
    )

    create_workflow_order(
        conn,
        WorkflowCreateRequest(
            workflow_type=WorkflowType.ASSET_DISPOSAL,
            title="B206 研发测试备用工位区对外短租孵化处置申请",
            room_id=room_id_by_code["B206"],
            applicant="wu.hao",
            reason="阶段性闲置空间拟面向园区生态初创团队开放 6 个月短租。",
            payload={"disposal_mode": "lease_out", "monthly_rent_estimate": 26800},
            auto_submit=True,
        ),
        actor="wu.hao",
        actor_role=Role.REQUESTER,
    )
    conn.commit()
