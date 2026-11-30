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


def test_openapi_examples_are_accepted_by_the_documented_endpoints(tmp_path):
    with TestClient(create_app(tmp_path / "api.db")) as client:
        spec = client.get("/openapi.json").json()
        paths = spec["paths"]

        def example(path):
            schema = paths[path]["post"]["requestBody"]["content"]["application/json"]["schema"]
            name = schema.get("items", schema)["$ref"].rsplit("/", 1)[-1]
            payload = spec["components"]["schemas"][name]["examples"][0]
            return [payload] if schema.get("type") == "array" else payload

        preview = "/api/planning/preview"
        assert client.post(preview, json=example(preview)).status_code == 200
        drafts = "/api/planning/drafts"
        response = client.post(drafts, json=example(drafts), headers={"X-Role": "requester"})
        assert response.status_code == 201
        assert response.json()[0]["status"] == "draft"
        bulk = "/api/floors/{floor_id}/rooms/batch"
        floor = client.get("/api/floors").json()[0]["id"]
        assert client.post(bulk.format(floor_id=floor), json=example(bulk),
                           headers={"X-Role": "manager"}).status_code == 201


def test_complete_versioned_draft_flow_and_room_lock(tmp_path):
    app = create_app(tmp_path / "workflow.db")
    with TestClient(app) as client:
        rooms = {room["id"]: room for room in client.get("/api/rooms").json()}
        before_orders = client.get("/api/workflows").json()
        request = {"prompt": "最多搬迁 8 间，保留公共会议室"}
        preview = client.post("/api/planning/preview", json=request)
        assert preview.status_code == 200
        plan = preview.json()
        assert plan["status"] == "optimal"
        assert plan["constraints"]["max_moves"] == 8
        assert plan["after"]["over_quota_department_count"] == 0
        assert 0 < len(plan["moves"]) <= 8
        assert client.post("/api/planning/preview", json=request).json() == plan
        assert client.get("/api/workflows").json() == before_orders

        move = plan["moves"][0]
        room = rooms[move["room_id"]]
        payload = {"reason": "规划生成审批草稿", "moves": plan["moves"]}
        assert client.post("/api/planning/drafts", json=payload,
                           headers={"X-Role": "auditor"}).status_code == 403
        staged = client.post("/api/planning/drafts", json=payload,
                             headers={"X-Role": "requester", "X-Actor": "planner.user"})
        assert staged.status_code == 201
        orders = staged.json()
        assert len(orders) == len(plan["moves"])
        assert all(order["status"] == "draft" and order["workflow_type"] == "usage_allocation"
                   for order in orders)
        order = orders[0]
        assert {r["id"]: r for r in client.get("/api/rooms").json()} == rooms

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
        assert updated_room["department_id"] == move["to_department_id"]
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


def test_nested_insert_geometry_labels_and_feature_metadata():
    def entity(kind, *fields):
        return "\n".join(map(str, (0, kind, *fields))) + "\n"

    line = entity("LINE", 8, "0", 10, 1, 20, 2, 11, 3, 21, 2)
    source = (
        entity("SECTION", 2, "TABLES")
        + entity("LAYER", 2, "door-symbol", 62, 7)
        + entity("LAYER", 2, "EXIT", 1000, "fire passage")
        + entity("LAYER", 2, "HIDDEN", 62, -7)
        + entity("ENDSEC")
        + entity("SECTION", 2, "BLOCKS")
        + entity("BLOCK", 2, "ROOM", 10, 1, 20, 2)
        + entity("LWPOLYLINE", 70, 1, 10, 1, 20, 2, 10, 5, 20, 2,
                 10, 5, 20, 5, 10, 1, 20, 5)
        + entity("MTEXT", 10, 3, 20, 3, 3, "N", 1, "201")
        + entity("ENDBLK")
        + entity("BLOCK", 2, "ASSEMBLY")
        + entity("INSERT", 2, "ROOM", 10, 2, 20, 3)
        + entity("ENDBLK")
        + entity("BLOCK", 2, "SYMBOL", 10, 1, 20, 2)
        + line
        + entity("ENDBLK")
        + entity("ENDSEC")
        + entity("SECTION", 2, "ENTITIES")
        + entity("INSERT", 2, "ASSEMBLY", 8, "ROOMS", 10, 10, 20, 20, 41, 2, 42, 3, 50, 90)
        + entity("INSERT", 2, "SYMBOL", 8, "door-symbol", 10, 10, 20, 20, 41, 2, 42, 3, 50, 90)
        + entity("ARC", 8, "WINDOW", 10, 30, 20, 30, 40, 2, 50, 350, 51, 10)
        + entity("LINE", 8, "EXIT", 10, 0, 20, 0, 11, 0, 21, 10)
        + entity("CIRCLE", 8, "HIDDEN", 10, 100, 20, 100, 40, 10)
        + entity("ENDSEC") + entity("EOF")
    )
    result = parse_dxf_floorplan(source, usable_ratio=1)
    assert [(room.room_code, room.layer, room.gross_area_sqm) for room in result.rooms] == [
        ("N201", "ROOMS", 72),
    ]
    features = {item.kind: item for item in result.features}
    assert set(features) == {"door", "window", "egress"}
    assert [p.x for p in features["door"].vertices] == pytest.approx([10, 10])
    assert [p.y for p in features["door"].vertices] == pytest.approx([20, 24])
    assert len(features["window"].vertices) == 21
    assert features["window"].vertices[10].x == pytest.approx(32)
    filtered = parse_dxf_floorplan(source, ignored_layers={"window"})
    assert {item.kind for item in filtered.features} == {"door", "egress"}


@pytest.mark.parametrize("cluster", [False, True])
@pytest.mark.parametrize("release", [False, True])
def test_optimizer_matches_exhaustive_search_under_combined_constraints(cluster, release):
    from itertools import product

    limits = {1: 45, 2: 50, 3: 35}
    departments = [
        dict(id=i, code=str(i), name=str(i), category="R", authorized_headcount=1,
             per_capita_quota_sqm=limit, shared_allowance_sqm=0)
        for i, limit in limits.items()
    ]
    rooms = [
        dict(id=i, room_code=str(i), room_name="Public meeting" if i == 6 else "Lab",
             floor_id=floor, department_id=dept, status="vacant" if dept is None else "occupied",
             usable_area_sqm=area, gross_area_sqm=area, workstation_capacity=1, version=1)
        for i, (floor, dept, area) in enumerate(
            [(1, 1, 25), (2, 1, 25), (1, 1, 20), (2, 2, 25), (3, 3, 20), (2, None, 10)], 1
        )
    ]
    options = PlanningConstraints(cluster_by_floor=cluster, allow_release=release,
                                  max_moves=2, floor_ids=[1, 2], protected_room_ids=[1])
    baseline = tuple(room["department_id"] for room in rooms)
    possible = []
    for targets in product(*[(dept,) if i in {0, 4, 5} else (*limits, *((None,) if release else ()))
                             for i, dept in enumerate(baseline)]):
        moves = sum(a != b for a, b in zip(targets, baseline))
        if moves > 2 or any(sum(r["usable_area_sqm"] for r, d in zip(rooms, targets) if d == dept) > cap
                            for dept, cap in limits.items()):
            continue
        floors = {(dept, room["floor_id"]) for dept, room in zip(targets, rooms) if dept is not None}
        tie = tuple((a != b, a is None, a or 0) for a, b in zip(targets, baseline))
        possible.append(((moves, len(floors) if cluster else 0, tie), targets))
    expected = min(possible)[1]
    for ds, rs in [(departments, rooms), (departments[::-1], rooms[::-1])]:
        result = optimize_allocation(ds, rs, options)
        assert result["status"] == "optimal"
        assert result["after"].over_quota_department_count == 0
        assigned = {m["room_id"]: m["to_department_id"] for m in result["moves"]}
        assert tuple(assigned.get(i, d) for i, d in enumerate(baseline, 1)) == expected


@pytest.mark.parametrize("method", list(Method))
@pytest.mark.parametrize("monthly", [False, True])
def test_depreciation_http_formats_agree(tmp_path, method, monthly):
    import csv
    import io
    import xml.etree.ElementTree as ET

    with TestClient(create_app(tmp_path / "reports.db")) as client:
        room = next(r for r in client.get("/api/rooms").json() if r["asset_original_value"] > 0)
        options = dict(method=method.value, monthly=str(monthly).lower(), years=2, room_id=room["id"])
        reports = {fmt: client.get(f"/api/reports/depreciation.{fmt}", params=options)
                   for fmt in ["json", "csv", "html"]}
        assert all(response.status_code == 200 for response in reports.values())
        data = reports["json"].json()
        csv_rows = list(csv.DictReader(io.StringIO(reports["csv"].text.lstrip("\ufeff"))))
        html_rows = ET.fromstring(reports["html"].text.split("<table>", 1)[1].split("</table>", 1)[0]
                                  .join(("<table>", "</table>"))).findall("./tbody/tr")
        assert len(data) == len(csv_rows) == len(html_rows) == (24 if monthly else 2)
        assert float(data[-1]["closing"]) == pytest.approx(room["asset_original_value"] * 0.05, abs=0.005)
        for row, csv_row, html_row in zip(data, csv_rows, html_rows):
            assert float(row["depreciation"]) == float(csv_row["depreciation"]) == float(html_row[8].text)
        assert "table-header-group" in reports["html"].text


def test_bulk_room_round_trip_and_utilization(tmp_path):
    with TestClient(create_app(tmp_path / "bulk.db")) as client:
        floors = client.get("/api/floors").json()
        # A floor in another building can have its own independent room code.
        source, target = floors[0]["id"], floors[-1]["id"]
        data = client.get(f"/api/floors/{source}/rooms/batch").json()
        assert data and data[0]["polygon_json"]
        one = {**data[0], "room_code": "ROUNDTRIP-01", "status": "occupied"}
        endpoint = f"/api/floors/{target}/rooms/batch"
        util = f"/api/analytics/utilization?floor_id={target}"
        before = client.get(util).json()[-1]
        assert client.post(endpoint, json=[one], headers={"X-Role": "auditor"}).status_code == 403
        assert client.post(endpoint, json=[one], headers={"X-Role": "manager"}).json() == {"imported": 1}
        assert one in client.get(endpoint).json()
        assert client.post(endpoint, json=[{**one, "room_code": "ROLLBACK"}, one],
                           headers={"X-Role": "manager"}).status_code == 409
        assert all(room["room_code"] != "ROLLBACK" for room in client.get(endpoint).json())
        after = client.get(util).json()[-1]
        for field in ("total_sqm", "active_sqm"):
            assert after[field] - before[field] == pytest.approx(one["usable_area_sqm"], abs=0.01)
        assert after["utilization_pct"] == round(after["active_sqm"] / after["total_sqm"] * 100, 2)


def test_maintenance_sla_reports_open_breach_and_completed_on_time(tmp_path):
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    with TestClient(create_app(tmp_path / "sla.db")) as client:
        room = client.get("/api/rooms").json()[0]
        opened = client.post("/api/workflows", headers={"X-Role": "requester"}, json={
            "workflow_type": "maintenance_order", "title": "SLA check", "room_id": room["id"],
            "auto_submit": True,
        }).json()
        submitted = datetime.fromisoformat(opened["updated_at"].replace("Z", "+00:00"))
        with patch("app.v2_api.datetime") as clock:
            clock.now.return_value = submitted + timedelta(hours=2)
            clock.fromisoformat = datetime.fromisoformat
            response = client.get("/api/analytics/maintenance-sla", params={"hours": 1})
        assert response.status_code == 200
        item = next(row for row in response.json() if row["id"] == opened["id"])
        assert item["submitted_at"] and item["breached"] and item["overdue_hours"] >= 0
        assert datetime.fromisoformat(item["due_at"]) == datetime.fromisoformat(
            item["submitted_at"]
        ) + timedelta(hours=1)
        # Completing the order before its deadline stops the SLA clock.
        for version, action in enumerate(("approve", "execute"), start=opened["version"]):
            transitioned = client.post(f"/api/workflows/{opened['id']}/transition",
                                       headers={"X-Role": "admin"},
                                       json={"action": action, "expected_version": version})
            assert transitioned.status_code == 200
        with patch("app.v2_api.datetime") as clock:
            clock.now.return_value = submitted + timedelta(days=7)
            response = client.get("/api/analytics/maintenance-sla", params={"hours": 1})
        item = next(row for row in response.json() if row["id"] == opened["id"])
        assert item["status"] == "executed" and item["executed_at"]
        assert not item["breached"] and item["overdue_hours"] == 0
