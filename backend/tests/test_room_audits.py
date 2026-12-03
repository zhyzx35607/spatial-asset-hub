from __future__ import annotations


def test_room_audit_snapshots_assignments_resumes_counts_and_exports(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    a105 = rooms["A105"]
    a102 = rooms["A102"]
    expected = client.get(f"/api/assets?room_id={a105['id']}").json()
    assert [asset["asset_id"] for asset in expected] == ["EQ-A105-001", "EQ-A105-002"]

    misplaced_before = client.get("/api/assets/EQ-A102-001").json()
    asset_page = client.get(f"/assets/{misplaced_before['asset_id']}")
    assert asset_page.status_code == 200
    assert asset_page.headers["content-type"].startswith("text/html")
    assert "Portable Calibration Tablet" in asset_page.text
    created = client.post("/api/room-audits", json={"room_id": a105["id"]})
    assert created.status_code == 201
    audit = created.json()
    assert audit["counts"] == {"expected": 2, "found": 0, "not_found": 0, "pending": 2, "unexpected": 0}

    first, second = audit["entries"]
    updated = client.patch(
        f"/api/room-audits/{audit['id']}/entries/{first['id']}",
        json={"status": "found", "observation": "Power and display checked."},
    )
    assert updated.status_code == 200
    client.patch(
        f"/api/room-audits/{audit['id']}/entries/{second['id']}",
        json={"status": "not_found", "observation": "Not on the equipment shelf."},
    )
    unexpected = client.post(
        f"/api/room-audits/{audit['id']}/unexpected",
        json={"asset_id": misplaced_before["asset_id"], "observation": "Found in the A105 cabinet."},
    )
    assert unexpected.status_code == 200
    assert unexpected.json()["counts"] == {
        "expected": 2,
        "found": 1,
        "not_found": 1,
        "pending": 0,
        "unexpected": 1,
    }

    resumed = client.post("/api/room-audits", json={"room_id": a105["id"]}).json()
    assert resumed["id"] == audit["id"]
    assert resumed["entries"][0]["observation"] == "Power and display checked."
    active = client.get("/api/room-audits?status=in_progress").json()
    assert [item["id"] for item in active] == [audit["id"]]

    completed = client.post(f"/api/room-audits/{audit['id']}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["counts"]["pending"] == 0
    assert client.get(f"/api/assets/{misplaced_before['asset_id']}").json() == misplaced_before

    report = client.get(f"/api/room-audits/{audit['id']}/export.csv")
    assert report.status_code == 200
    assert "Not Found,A105,EQ-A105-002" in report.text
    assert "Unexpected,A105,EQ-A102-001" in report.text
    assert "EQ-A105-001" not in report.text
    assert client.get(f"/api/assets/{misplaced_before['asset_id']}").json()["assigned_room_id"] == a102["id"]
