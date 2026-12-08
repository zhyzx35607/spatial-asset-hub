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
    assert f"saved=location_mismatch" in added.headers["location"]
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
