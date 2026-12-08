"""End-to-end API tests covering 4-level spatial ledger, 5 workflow lifecycles,
optimistic lock 409 conflicts, RBAC role guards, DXF upload/import, and CSV exports.
"""

from __future__ import annotations

import csv
import io

import pytest
from app.seed import build_ascii_dxf
from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_four_level_spatial_hierarchy_seeded(client: TestClient):
    campuses = client.get("/api/campuses").json()
    assert len(campuses) == 1
    assert "星云科创园" in campuses[0]["name"]

    buildings = client.get("/api/buildings", params={"campus_id": campuses[0]["id"]}).json()
    assert len(buildings) == 2
    assert {b["code"] for b in buildings} == {"BLD-A", "BLD-B"}

    floors = client.get("/api/floors").json()
    assert len(floors) == 5

    rooms = client.get("/api/rooms").json()
    assert len(rooms) == 36
    assert all(
        room["svg_path"].startswith("M ")
        for room in rooms
        if room["room_code"] != "STK-101"
    )


def test_filter_rooms_by_floor_and_status(client: TestClient):
    vacant_rooms = client.get("/api/rooms", params={"status": "vacant"}).json()
    assert len(vacant_rooms) >= 3
    assert all(r["status"] == "vacant" for r in vacant_rooms)

    single = client.get(f"/api/rooms/{vacant_rooms[0]['id']}").json()
    assert single["room_code"] == vacant_rooms[0]["room_code"]


def test_get_nonexistent_room_returns_404(client: TestClient):
    resp = client.get("/api/rooms/99999")
    assert resp.status_code == 404


def test_quotas_endpoint_detects_over_quota_department(client: TestClient):
    resp = client.get("/api/quotas")
    assert resp.status_code == 200
    body = resp.json()
    assert body["over_quota_department_count"] >= 1
    ai_dept = next(i for i in body["items"] if i["department_code"] == "DEPT-AI")
    assert ai_dept["alert_level"] in {"over_quota", "critical"}
    assert ai_dept["over_quota_rate_pct"] > 0


@pytest.mark.parametrize(
    "wf_type,payload,expected_room_status",
    [
        (
            "ownership_registration",
            {"ownership_type": "shared_equity", "certificate_no": "CERT-NEW-888", "asset_original_value": 990000.0},
            "vacant",
        ),
        (
            "space_configuration",
            {"room_type": "lab", "workstation_capacity": 30, "reserve_space": True},
            "reserved",
        ),
        (
            "usage_allocation",
            {"allocation_mode": "assign", "workstation_capacity": 22},
            "occupied",
        ),
        (
            "maintenance_order",
            {"maintenance_stage": "in_maintenance"},
            "maintenance",
        ),
        (
            "asset_disposal",
            {"disposal_mode": "retire"},
            "retired",
        ),
    ],
)
def test_all_five_workflow_lifecycles_draft_to_executed(
    client: TestClient,
    wf_type: str,
    payload: dict,
    expected_room_status: str,
):
    vacant = client.get("/api/rooms", params={"status": "vacant"}).json()[0]
    depts = client.get("/api/departments").json()
    room_id = vacant["id"]
    initial_room_version = vacant["version"]

    create_resp = client.post(
        "/api/workflows",
        headers={"X-Actor": "chen.yu", "X-Role": "requester"},
        json={
            "workflow_type": wf_type,
            "title": f"测试工单-{wf_type}",
            "room_id": room_id,
            "target_department_id": depts[0]["id"],
            "applicant": "chen.yu",
            "reason": "全生命周期自动化验证",
            "payload": payload,
            "auto_submit": False,
        },
    )
    assert create_resp.status_code == 201
    wf = create_resp.json()
    assert wf["status"] == "draft"
    assert wf["version"] == 1

    # 1. draft -> submitted
    sub_resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "chen.yu", "X-Role": "requester"},
        json={"action": "submit", "expected_version": 1, "comment": "提交审批"},
    )
    assert sub_resp.status_code == 200
    assert sub_resp.json()["status"] == "submitted"
    assert sub_resp.json()["version"] == 2

    # 2. submitted -> approved
    app_resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "mgr.lin", "X-Role": "manager"},
        json={"action": "approve", "expected_version": 2, "comment": "审批通过"},
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "approved"
    assert app_resp.json()["version"] == 3

    # 3. approved -> executed
    exe_resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "admin.ops", "X-Role": "admin"},
        json={"action": "execute", "expected_version": 3, "comment": "执行空间台账变更"},
    )
    assert exe_resp.status_code == 200
    assert exe_resp.json()["status"] == "executed"
    assert exe_resp.json()["version"] == 4

    # Verify room ledger side-effect & room version bump
    updated_room = client.get(f"/api/rooms/{room_id}").json()
    assert updated_room["status"] == expected_room_status
    assert updated_room["version"] == initial_room_version + 1

    # Verify immutable audit trail has 4 entries (create, submit, approve, execute)
    audits = client.get(f"/api/workflows/{wf['id']}/audits").json()
    assert len(audits) == 4
    assert [a["action"] for a in audits] == ["create", "submit", "approve", "execute"]


def test_workflow_rejection_path_and_terminal_guard(client: TestClient):
    room = client.get("/api/rooms", params={"status": "vacant"}).json()[0]
    wf = client.post(
        "/api/workflows",
        headers={"X-Actor": "user.a", "X-Role": "requester"},
        json={
            "workflow_type": "maintenance_order",
            "title": "测试驳回流程",
            "room_id": room["id"],
            "auto_submit": True,
        },
    ).json()
    assert wf["status"] == "submitted"

    rej = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "mgr.a", "X-Role": "manager"},
        json={"action": "reject", "expected_version": 1, "comment": "预算科目不符，退回重填"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"

    # Rejected order cannot be executed
    illegal = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "admin.a", "X-Role": "admin"},
        json={"action": "execute", "expected_version": 2, "comment": "尝试强行执行"},
    )
    assert illegal.status_code == 400


def test_illegal_state_jump_draft_directly_to_approve_blocked(client: TestClient):
    room = client.get("/api/rooms").json()[0]
    wf = client.post(
        "/api/workflows",
        headers={"X-Actor": "user.a", "X-Role": "requester"},
        json={
            "workflow_type": "asset_disposal",
            "title": "草稿直接审批拦截测试",
            "room_id": room["id"],
            "auto_submit": False,
        },
    ).json()
    resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "admin.a", "X-Role": "admin"},
        json={"action": "approve", "expected_version": 1},
    )
    assert resp.status_code == 400
    assert "Illegal workflow state transition" in resp.json()["detail"]


def test_optimistic_lock_stale_version_returns_409_conflict(client: TestClient):
    room = client.get("/api/rooms", params={"status": "vacant"}).json()[0]
    wf = client.post(
        "/api/workflows",
        headers={"X-Actor": "req.1", "X-Role": "requester"},
        json={
            "workflow_type": "maintenance_order",
            "title": "并发乐观锁冲突测试",
            "room_id": room["id"],
            "auto_submit": True,
        },
    ).json()
    assert wf["version"] == 1

    # Manager A approves with version=1 -> succeeds, bumps version to 2
    ok_resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "mgr.A", "X-Role": "manager"},
        json={"action": "approve", "expected_version": 1, "comment": "A审批通过"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["version"] == 2

    # Manager B concurrently submits stale expected_version=1 -> HTTP 409 Conflict!
    stale_resp = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "mgr.B", "X-Role": "manager"},
        json={"action": "reject", "expected_version": 1, "comment": "B并发驳回"},
    )
    assert stale_resp.status_code == 409
    assert "Optimistic lock conflict" in stale_resp.json()["detail"]


def test_rbac_permissions_enforced_across_roles(client: TestClient):
    room = client.get("/api/rooms").json()[0]

    # Auditor cannot create workflow
    aud_create = client.post(
        "/api/workflows",
        headers={"X-Actor": "auditor.z", "X-Role": "auditor"},
        json={
            "workflow_type": "maintenance_order",
            "title": "审计员越权创建测试",
            "room_id": room["id"],
            "auto_submit": True,
        },
    )
    assert aud_create.status_code == 403

    # Requester creates & submits legitimately
    wf = client.post(
        "/api/workflows",
        headers={"X-Actor": "req.z", "X-Role": "requester"},
        json={
            "workflow_type": "maintenance_order",
            "title": "申请人越权自审测试",
            "room_id": room["id"],
            "auto_submit": True,
        },
    ).json()

    # Requester cannot approve their own (or any) workflow
    req_approve = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "req.z", "X-Role": "requester"},
        json={"action": "approve", "expected_version": 1},
    )
    assert req_approve.status_code == 403

    # Invalid role header returns 400
    bad_role = client.post(
        f"/api/workflows/{wf['id']}/transition",
        headers={"X-Actor": "req.z", "X-Role": "super_hacker"},
        json={"action": "approve", "expected_version": 1},
    )
    assert bad_role.status_code == 400


def test_dxf_multipart_upload_and_floor_import_api(client: TestClient):
    custom_dxf = build_ascii_dxf(
        [
            ("LAB", "X101 量子传感实验室", [(0, 0), (12, 0), (12, 10), (0, 10)]),
            ("OFFICE", "X102 联合攻关室", [(12, 0), (24, 0), (24, 10), (12, 10)]),
        ],
        outline=(0, 0, 24, 10),
    )

    # Multipart file upload preview
    upload_resp = client.post(
        "/api/dxf/parse",
        files={"file": ("quantum_floor.dxf", custom_dxf.encode("utf-8"), "application/dxf")},
        data={"scale_to_meter": "1.0", "usable_ratio": "0.85"},
    )
    assert upload_resp.status_code == 200
    parsed = upload_resp.json()
    assert len(parsed["rooms"]) == 2
    assert parsed["total_gross_area_sqm"] == pytest.approx(240.0)

    # Requester blocked from importing DXF into ledger
    floors = client.get("/api/floors").json()
    target_floor_id = floors[-1]["id"]
    forbidden = client.post(
        f"/api/floors/{target_floor_id}/import-dxf",
        headers={"X-Actor": "req.1", "X-Role": "requester"},
        json={"dxf_content": custom_dxf, "source_name": "quantum_floor.dxf", "replace_existing": True},
    )
    assert forbidden.status_code == 403

    # Manager imports and replaces floor rooms
    imp_resp = client.post(
        f"/api/floors/{target_floor_id}/import-dxf",
        headers={"X-Actor": "mgr.1", "X-Role": "manager"},
        json={"dxf_content": custom_dxf, "source_name": "quantum_floor.dxf", "replace_existing": True},
    )
    assert imp_resp.status_code == 200
    imported_rooms = imp_resp.json()
    assert [r["room_code"] for r in imported_rooms] == ["X101", "X102"]


def test_dashboard_overview_and_csv_exports(client: TestClient):
    ov = client.get("/api/analytics/overview")
    assert ov.status_code == 200
    data = ov.json()
    assert data["campus_count"] == 1
    assert data["building_count"] == 2
    assert data["room_count"] == 36
    assert len(data["floor_utilization"]) == 5

    rooms_csv = client.get("/api/reports/rooms.csv")
    assert rooms_csv.status_code == 200
    assert "text/csv" in rooms_csv.headers["content-type"]
    decoded = rooms_csv.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(decoded)))
    assert rows[0][0] == "园区名称"
    assert len(rows) == 37  # 1 header + 36 rooms

    quotas_csv = client.get("/api/reports/quotas.csv")
    assert quotas_csv.status_code == 200
    q_rows = list(csv.reader(io.StringIO(quotas_csv.content.decode("utf-8-sig"))))
    assert q_rows[0][0] == "部门编码"
    assert len(q_rows) == 7  # 1 header + 6 departments
