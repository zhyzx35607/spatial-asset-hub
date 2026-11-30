import pytest
from fastapi.testclient import TestClient

from app.analytics import report_csv
from app.copilot import parse_constraints
from app.depreciation import Method, depreciation_schedule
from app.dxf_diff import compare_dxf, intersection_area
from app.dxf_parser import parse_dxf_floorplan
from app.main import create_app
from app.optimizer import PlanningConstraints, optimize_allocation


def dxf_room(code, width=10, layer="ROOM", x=0):
    return "\n".join(["0", "SECTION", "2", "ENTITIES", "0", "LWPOLYLINE", "8", layer, "70", "1",
                      "10", str(x), "20", "0", "10", str(x + width), "20", "0",
                      "10", str(x + width), "20", "10", "10", str(x), "20", "10",
                      "0", "TEXT", "8", "LABEL", "10", str(x + 2), "20", "2", "1", code,
                      "0", "ENDSEC", "0", "EOF"])


def test_dxf_diff_area_change_and_svg():
    report = compare_dxf(dxf_room("A"), dxf_room("A", 12))
    assert report["changes"][0]["kind"] == "area_changed"
    assert report["changes"][0]["delta_sqm"] == 20
    assert "<svg" in report["svg"]


def test_dxf_diff_reports_label_changes_when_boundary_grows():
    report = compare_dxf(dxf_room("OLD", 10), dxf_room("NEW", 12))
    assert report["changes"][0]["kind"] == "label_changed"
    assert report["changes"][0]["labels_changed"] is True


def test_concave_intersection_exact():
    polygon = [(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)]
    assert intersection_area(polygon, polygon) == pytest.approx(7)


def test_circle_dxf_feature_and_dxf_units():
    source = "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n6\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n"
    source += "0\nCIRCLE\n8\nROOM\n10\n0\n20\n0\n40\n5\n"
    source += "0\nENDSEC\n0\nEOF\n"
    result = parse_dxf_floorplan(source, usable_ratio=1)
    assert result.units == "meters"
    assert result.rooms[0].gross_area_sqm == pytest.approx(78.54, abs=0.02)


def test_depreciation_methods_preserve_residual_and_monthly_total():
    for method in Method:
        annual = depreciation_schedule(1200, 120, 5, method)
        monthly = depreciation_schedule(1200, 120, 5, method, monthly=True)
        assert len(monthly) == 60
        assert annual[-1]["closing"] == 120
        assert monthly[-1]["closing"] == 120


def test_copilot_compiles_protection_move_limit_and_floor():
    rooms = [{"id": 2, "room_code": "A-12", "floor_id": 4}]
    parsed = parse_constraints("保留 A-12，最多搬迁 2 间，floor ids: 4", rooms, PlanningConstraints())
    assert parsed.protected_room_ids == [2]
    assert parsed.max_moves == 2
    assert parsed.floor_ids == [4]


def test_optimizer_reassigns_to_fit_department_quotas():
    departments = [
        {"id": 1, "code": "D1", "name": "D1", "category": "R", "authorized_headcount": 1,
         "per_capita_quota_sqm": 50, "shared_allowance_sqm": 0},
        {"id": 2, "code": "D2", "name": "D2", "category": "R", "authorized_headcount": 4,
         "per_capita_quota_sqm": 50, "shared_allowance_sqm": 0},
    ]
    rooms = [
        {"id": 1, "room_code": "A", "floor_id": 1, "department_id": 1, "status": "occupied",
         "usable_area_sqm": 60, "gross_area_sqm": 60, "workstation_capacity": 5, "version": 1},
        {"id": 2, "room_code": "B", "floor_id": 1, "department_id": 1, "status": "occupied",
         "usable_area_sqm": 30, "gross_area_sqm": 30, "workstation_capacity": 2, "version": 1},
    ]
    result = optimize_allocation(departments, rooms)
    assert result["status"] == "optimal"
    assert len(result["moves"]) == 1
    assert result["after"].over_quota_department_count == 0


def test_report_escapes_spreadsheet_formula():
    assert "'=2+2" in report_csv([{"code": "=2+2"}], ["code"])


def test_v2_routes_are_in_openapi(tmp_path):
    app = create_app(tmp_path / "api.db")
    with TestClient(app) as client:
        paths = client.get("/openapi.json").json()["paths"]
        assert "/api/planning/preview" in paths
        assert "/api/floors/{floor_id}/rooms/batch" in paths


def test_complete_versioned_draft_flow_and_room_lock(tmp_path):
    app = create_app(tmp_path / "workflow.db")
    with TestClient(app) as client:
        department_id = client.get("/api/departments").json()[0]["id"]
        room = client.get("/api/rooms").json()[0]
        preview = client.post("/api/planning/drafts", json={
            "reason": "规划生成审批草稿",
            "moves": [{
                "room_id": room["id"], "room_version": room["version"],
                "to_department_id": department_id,
            }],
        }, headers={"X-Role": "requester", "X-Actor": "planner.user"})
        assert preview.status_code == 201
        order = preview.json()[0]
        assert order["status"] == "draft"
        forbidden = client.post(f"/api/planning/drafts", json={
            "moves": [{"room_id": room["id"], "room_version": room["version"],
                       "to_department_id": department_id}],
        }, headers={"X-Role": "auditor"})
        assert forbidden.status_code == 403

        def transition(action, version, role="admin"):
            return client.post(f"/api/workflows/{order['id']}/transition",
                               headers={"X-Role": role, "X-Actor": "planner.user"},
                               json={"action": action, "expected_version": version})

        assert transition("submit", 1).json()["version"] == 2
        assert transition("approve", 2).json()["version"] == 3
        executed = transition("execute", 3)
        assert executed.status_code == 200
        assert executed.json()["version"] == 4
        conflict = transition("execute", 3)
        assert conflict.status_code == 409
        updated_room = client.get(f"/api/rooms/{room['id']}").json()
        assert updated_room["department_id"] == department_id
        assert updated_room["version"] == room["version"] + 1


@pytest.mark.parametrize("case_id", range(30))
def test_complex_fixture_against_analytic_reference(case_id):
    from pathlib import Path

    from benchmarks.dxf_suite import generate_case, validate_case

    fixture = Path(__file__).resolve().parents[1] / "benchmarks" / "generated" / f"complex_{case_id + 1:02d}.dxf"
    source = fixture.read_text(encoding="utf-8")
    assert source == generate_case(case_id)
    report = validate_case(case_id, source)
    assert report["labels_matched"] == 7
    assert report["area_error_sqm"] < 1e-4


@pytest.mark.parametrize(("method", "expected"), [
    (Method.STRAIGHT_LINE, [225, 225, 225, 225]),
    (Method.DOUBLE_DECLINING, [500, 250, 125, 25]),
    (Method.SUM_OF_YEARS, [360, 270, 180, 90]),
])
@pytest.mark.parametrize("monthly", [False, True])
def test_depreciation_known_amounts(method, expected, monthly):
    rows = depreciation_schedule(1000, 100, 4, method, monthly)
    totals = [sum(row["depreciation"] for row in rows if row["year"] == year) for year in range(1, 5)]
    assert totals == expected
    assert sum(row["depreciation"] for row in rows) == 900


@pytest.mark.parametrize(("old_x", "new_x", "old_width", "new_width", "expected"), [
    (0, 0, 10, 10, []),
    (0, 10, 10, 10, ["added", "removed"]),
    (0, 2, 10, 10, ["geometry_changed"]),
    (0, 0, 10, 15, ["area_changed"]),
    (0, -1, 10, 4, ["area_changed"]),
])
def test_polygon_diff_classifications(old_x, new_x, old_width, new_width, expected):
    result = compare_dxf(dxf_room("A", old_width, x=old_x), dxf_room("A", new_width, x=new_x))
    assert sorted(change["kind"] for change in result["changes"]) == expected


@pytest.mark.parametrize(("reverse", "expected"), [(False, "split"), (True, "merged")])
def test_dxf_partition_changes(reverse, expected):
    whole = dxf_room("A", 20)
    second = dxf_room("B", 10, x=10).split("2\nENTITIES\n", 1)[1]
    split = dxf_room("A").split("0\nENDSEC", 1)[0] + second
    result = compare_dxf(*( (split, whole) if reverse else (whole, split) ))
    assert [(c["kind"], c["delta_sqm"]) for c in result["changes"]] == [(expected, 0)]


@pytest.mark.parametrize(("prompt", "expected"), [
    ("do not release", {"allow_release": False}),
    ("不允许腾退", {"allow_release": False}),
    ("no clustering", {"cluster_by_floor": False}),
    ("最多移动 0 间", {"max_moves": 0}),
    ("at most 3", {"max_moves": 3}),
    ("protect A-1 and A-1; floor ids: 7/3", {"protected_room_ids": [1], "floor_ids": [3, 7]}),
    ("protect A-11", {"protected_room_ids": [2]}),
    ("preserve public meeting rooms", {"preserve_public_meetings": True}),
])
def test_copilot_constraint_variants(prompt, expected):
    rooms = [{"id": i, "room_code": code} for i, code in enumerate(("A-1", "A-11"), 1)]
    result = parse_constraints(prompt, rooms, PlanningConstraints(preserve_public_meetings=False)).model_dump()
    assert {key: result[key] for key in expected} == expected


@pytest.mark.parametrize(("constraints", "expected"), [
    (PlanningConstraints(allow_release=False), "optimal"),
    (PlanningConstraints(max_moves=0), "infeasible"),
    (PlanningConstraints(protected_room_ids=[2]), "infeasible"),
    (PlanningConstraints(floor_ids=[1]), "infeasible"),
    (PlanningConstraints(protected_room_ids=[1], max_moves=1), "optimal"),
])
def test_optimizer_limits_and_protected_spaces(constraints, expected):
    departments = [
        dict(id=i, code=str(i), name=str(i), category="R", authorized_headcount=1,
             per_capita_quota_sqm=limit, shared_allowance_sqm=0)
        for i, limit in enumerate((40, 100), 1)
    ]
    rooms = [
        dict(id=i, room_code=str(i), room_name="实验室", room_type="office", floor_id=i, department_id=1,
             status="occupied", usable_area_sqm=area, gross_area_sqm=area, workstation_capacity=1, version=1)
        for i, area in enumerate((20, 50), 1)
    ]
    result = optimize_allocation(departments, rooms, constraints)
    assert result["status"] == expected
    if expected == "optimal":
        assert [move["room_id"] for move in result["moves"]] == [2]
        assert result["after"].over_quota_department_count == 0


@pytest.mark.parametrize(("role", "delta", "status"), [
    ("auditor", 0, 403), ("requester", 0, 201), ("manager", 1, 409), ("admin", 1, 409),
])
def test_allocation_batch_permissions_and_optimistic_lock(tmp_path, role, delta, status):
    with TestClient(create_app(tmp_path / "rbac.db")) as client:
        room = client.get("/api/rooms").json()[0]
        result = client.post("/api/planning/drafts", headers={"X-Role": role}, json={"moves": [
            {"room_id": room["id"], "room_version": room["version"] + delta, "to_department_id": None},
        ]})
        assert result.status_code == status
        assert client.get(f"/api/rooms/{room['id']}").json()["version"] == room["version"]


def test_dxf_room_diff_detects_merge_and_split_with_exact_area():
    whole = dxf_room("OPEN", 20)
    left = dxf_room("LEFT", 10)
    right = dxf_room("RIGHT", 10, x=10)
    old_split = left.split("0\nENDSEC", 1)[0] + right.split("2\nENTITIES\n", 1)[1]
    merged = compare_dxf(old_split, whole)
    split = compare_dxf(whole, old_split)
    assert [(item["kind"], item["delta_sqm"]) for item in merged["changes"]] == [("merged", 0)]
    assert [(item["kind"], item["delta_sqm"]) for item in split["changes"]] == [("split", 0)]


def test_dxf_diff_detects_independent_added_removed_rooms():
    empty = "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF"
    report = compare_dxf(empty, dxf_room("NEW"))
    assert [change["kind"] for change in report["changes"]] == ["added"]
    report = compare_dxf(dxf_room("OLD"), empty)
    assert [change["kind"] for change in report["changes"]] == ["removed"]


def test_spatial_history_tracks_room_ledger_changes(tmp_path):
    with TestClient(create_app(tmp_path / "history.db")) as client:
        history = client.get("/api/analytics/utilization").json()
        assert history and all("utilization_pct" in item for item in history)
        room = client.get("/api/rooms").json()[0]
        assert room["version"] >= 1
