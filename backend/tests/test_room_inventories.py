from __future__ import annotations

import csv
import io
import sqlite3


def test_floor_and_room_inventory_persist_label_confirmation_and_export(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    floors = client.get("/api/floors").json()
    floor = next(item for item in floors if item["id"] == rooms["A105"]["floor_id"])

    floor_inventory = client.post("/api/room-inventories", json={"floor_id": floor["id"]}).json()
    assert floor_inventory["scope_type"] == "floor"
    assert floor_inventory["counts"]["expected"] == 8

    room = rooms["A105"]
    created = client.post("/api/room-inventories", json={"room_id": room["id"]})
    assert created.status_code == 201
    inventory = created.json()
    first, second = inventory["entries"]
    client.patch(
        f"/api/room-inventories/{inventory['id']}/entries/{first['id']}",
        json={"status": "found", "observation": "已核验。"},
    )
    resumed = client.get(f"/api/room-inventories/{inventory['id']}").json()
    assert resumed["entries"][0]["status"] == "found"
    client.patch(
        f"/api/room-inventories/{inventory['id']}/entries/{second['id']}",
        json={"status": "not_found", "observation": "现场未找到。"},
    )

    asset_id = "EQ-A102-001"
    page = client.get(f"/assets/{asset_id}?inventory_id={inventory['id']}")
    assert page.status_code == 200
    assert 'action="/room-inventories/from-label"' in page.text
    assert "实际所在房间（位置不符时必填）" in page.text
    added = client.post(
        "/room-inventories/from-label",
        data={
            "inventory_id": str(inventory["id"]),
            "asset_id": asset_id,
            "status": "location_mismatch",
            "observed_room_id": str(room["id"]),
        },
        follow_redirects=False,
    )
    assert added.status_code == 303
    assert "saved=location_mismatch" in added.headers["location"]
    assert "已记录为“位置不符”" in client.get(added.headers["location"]).text

    detail = client.get(f"/api/room-inventories/{inventory['id']}").json()
    assert detail["counts"] == {
        "expected": 2,
        "found": 1,
        "not_found": 1,
        "pending": 0,
        "unverified": 0,
        "location_mismatch": 1,
    }
    assert client.get(f"/api/room-inventories/{inventory['id']}?status=not_found").json()["entries"][0]["asset_id"] == second["asset_id"]
    csv_response = client.get(f"/api/room-inventories/{inventory['id']}/export.csv")
    exported = list(csv.DictReader(io.StringIO(csv_response.text.lstrip("\ufeff"))))
    assert [row["资产编号"] for row in exported] == [second["asset_id"], asset_id]
    assert [row["差异类型"] for row in exported] == ["未找到", "位置不符"]
    assert client.get(f"/api/assets/{asset_id}").json()["assigned_room_id"] == rooms["A102"]["id"]


def test_room_stocktake_snapshots_persists_and_exports_all_five_assets(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    stocktake_room = rooms["STK-101"]
    other_room = rooms["A102"]
    asset_ids = [f"EQ-STK-101-{number:03d}" for number in range(1, 6)]

    created = client.post("/api/room-stocktakes", json={"room_id": stocktake_room["id"]})
    assert created.status_code == 201
    inventory_id = created.json()["id"]
    assert created.json()["counts"]["expected"] == 5
    assert created.json()["counts"]["unverified"] == 5

    # Moving and renaming an asset after creation must not rewrite this run's scope.
    with sqlite3.connect(client.app.state.db_path) as conn:
        conn.execute(
            "UPDATE room_assets SET assigned_room_id = ?, name = ? WHERE asset_id = ?",
            (other_room["id"], "改名后的工作站", asset_ids[0]),
        )

    entries = {entry["asset_id"]: entry for entry in created.json()["entries"]}
    assert len(entries) == 5
    assert entries[asset_ids[0]]["is_expected"] is True
    assert entries[asset_ids[0]]["asset"]["name"] == "研发工作站"
    assert entries[asset_ids[0]]["asset"]["assigned_room_code"] == "STK-101"

    for asset_id in asset_ids[:3]:
        response = client.patch(
            f"/api/room-stocktakes/{inventory_id}/entries/{entries[asset_id]['id']}",
            json={
                "status": "found",
                "observed_room_id": stocktake_room["id"],
                "observation": "现场已核对。",
            },
        )
        assert response.status_code == 200
    mismatch = client.patch(
        f"/api/room-stocktakes/{inventory_id}/entries/{entries[asset_ids[3]]['id']}",
        json={
            "status": "location_mismatch",
            "observed_room_id": other_room["id"],
            "observation": "发现于 A102。",
        },
    )
    assert mismatch.status_code == 200
    not_found = client.patch(
        f"/api/room-stocktakes/{inventory_id}/entries/{entries[asset_ids[4]]['id']}",
        json={"status": "not_found", "observation": "现场未找到。"},
    )
    assert not_found.status_code == 200

    resumed = client.get(f"/api/room-stocktakes/{inventory_id}").json()
    assert resumed["counts"] == {
        "expected": 5,
        "found": 3,
        "not_found": 1,
        "pending": 0,
        "unverified": 0,
        "location_mismatch": 1,
    }
    assert [row["asset_id"] for row in client.get(
        f"/api/room-stocktakes/{inventory_id}?status=not_found"
    ).json()["entries"]] == [asset_ids[4]]
    assert [row["asset_id"] for row in client.get(
        f"/api/room-stocktakes/{inventory_id}?status=pending"
    ).json()["entries"]] == []
    mismatch_entry = next(row for row in resumed["entries"] if row["asset_id"] == asset_ids[3])
    assert mismatch_entry["observed_room_code"] == "A102"
    assert mismatch_entry["observation"] == "发现于 A102。"
    moved_entry = next(row for row in resumed["entries"] if row["asset_id"] == asset_ids[0])
    assert moved_entry["current_assigned_room_code"] == "A102"
    assert moved_entry["asset"]["assigned_room_code"] == "STK-101"

    completed = client.post(f"/api/room-stocktakes/{inventory_id}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    exported = client.get(f"/api/room-stocktakes/{inventory_id}/export.csv")
    rows = list(csv.DictReader(io.StringIO(exported.text.lstrip("\ufeff"))))
    assert len(rows) == 5
    by_asset = {row["资产编号"]: row for row in rows}
    assert set(by_asset) == set(asset_ids)
    assert all(row["是否预期资产"] == "是" for row in rows)
    assert by_asset[asset_ids[0]]["资产名称"] == "研发工作站"
    assert by_asset[asset_ids[0]]["预期位置"] == "STK-101"
    assert by_asset[asset_ids[3]]["盘点状态"] == "位置不符"
    assert by_asset[asset_ids[3]]["发现位置"] == "A102"
    assert by_asset[asset_ids[3]]["备注"] == "发现于 A102。"
    assert by_asset[asset_ids[4]]["盘点状态"] == "未找到"
    assert by_asset[asset_ids[4]]["备注"] == "现场未找到。"

    for asset_id in asset_ids[1:]:
        asset = client.get(f"/api/assets/{asset_id}").json()
        expected_room_id = stocktake_room["id"]
        assert asset["assigned_room_id"] == expected_room_id


def test_room_stocktake_can_finish_with_unverified_assets(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    room = rooms["STK-101"]
    created = client.post("/api/room-stocktakes", json={"room_id": room["id"]})
    assert created.status_code == 201
    inventory = created.json()
    entry = inventory["entries"][0]

    missing_location = client.patch(
        f"/api/room-stocktakes/{inventory['id']}/entries/{entry['id']}",
        json={"status": "location_mismatch"},
    )
    assert missing_location.status_code == 422
    same_location = client.patch(
        f"/api/room-stocktakes/{inventory['id']}/entries/{entry['id']}",
        json={"status": "location_mismatch", "observed_room_id": room["id"]},
    )
    assert same_location.status_code == 422

    saved = client.patch(
        f"/api/room-stocktakes/{inventory['id']}/entries/{entry['id']}",
        json={"status": "found", "observed_room_id": room["id"]},
    )
    assert saved.status_code == 200
    completed = client.post(f"/api/room-stocktakes/{inventory['id']}/complete")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["counts"]["expected"] == 5
    assert completed.json()["counts"]["found"] == 1
    assert completed.json()["counts"]["pending"] == 4
    assert completed.json()["counts"]["unverified"] == 4

    rows = list(csv.DictReader(io.StringIO(
        client.get(f"/api/room-stocktakes/{inventory['id']}/export.csv").text.lstrip("\ufeff")
    )))
    assert len(rows) == 5
    pending_rows = [row for row in rows if row["盘点状态"] == "待核实"]
    assert len(pending_rows) == 4
    assert all(row["预期位置"] == "STK-101" for row in pending_rows)


def test_room_stocktake_add_asset_routes_validate_mismatch_location(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    expected_room = rooms["STK-101"]
    found_room = rooms["A102"]
    inventory = client.post(
        "/api/room-stocktakes", json={"room_id": expected_room["id"]}
    ).json()
    asset_id = inventory["entries"][0]["asset_id"]
    add_url = f"/api/room-stocktakes/{inventory['id']}/assets"

    same_room = client.post(
        add_url,
        json={
            "asset_id": asset_id,
            "status": "location_mismatch",
            "observed_room_id": expected_room["id"],
        },
    )
    assert same_room.status_code == 422
    unexpected_asset_id = "EQ-A102-001"
    missing_unexpected_location = client.post(
        add_url,
        json={"asset_id": unexpected_asset_id, "status": "location_mismatch"},
    )
    assert missing_unexpected_location.status_code == 422
    same_unexpected_location = client.post(
        add_url,
        json={
            "asset_id": unexpected_asset_id,
            "status": "location_mismatch",
            "observed_room_id": rooms["A102"]["id"],
        },
    )
    assert same_unexpected_location.status_code == 422
    label_missing_room = client.post(
        "/room-stocktakes/from-label",
        data={
            "inventory_id": inventory["id"],
            "asset_id": unexpected_asset_id,
            "status": "location_mismatch",
        },
        follow_redirects=False,
    )
    assert label_missing_room.status_code == 422
    saved = client.post(
        add_url,
        json={
            "asset_id": asset_id,
            "status": "location_mismatch",
            "observed_room_id": found_room["id"],
        },
    )
    assert saved.status_code == 200
    entry = next(row for row in saved.json()["entries"] if row["asset_id"] == asset_id)
    assert entry["status"] == "location_mismatch"
    assert entry["observed_room_code"] == "A102"

    floor_inventory = client.post(
        "/api/room-stocktakes", json={"floor_id": expected_room["floor_id"]}
    ).json()
    floor_asset_id = floor_inventory["entries"][0]["asset_id"]
    missing_floor_location = client.post(
        f"/api/room-stocktakes/{floor_inventory['id']}/assets",
        json={"asset_id": floor_asset_id, "status": "location_mismatch"},
    )
    assert missing_floor_location.status_code == 422
