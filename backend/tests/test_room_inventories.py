from __future__ import annotations

import csv
import io


def test_floor_and_room_inventory_persist_label_confirmation_and_export(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    floors = client.get("/api/floors").json()
    floor = next(item for item in floors if item["id"] == rooms["A105"]["floor_id"])

    floor_inventory = client.post("/api/room-inventories", json={"floor_id": floor["id"]}).json()
    assert floor_inventory["scope_type"] == "floor"
    assert floor_inventory["counts"]["expected"] == 3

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
        "location_mismatch": 1,
    }
    assert client.get(f"/api/room-inventories/{inventory['id']}?status=not_found").json()["entries"][0]["asset_id"] == second["asset_id"]
    csv_response = client.get(f"/api/room-inventories/{inventory['id']}/export.csv")
    exported = list(csv.DictReader(io.StringIO(csv_response.text.lstrip("\ufeff"))))
    assert [row["资产编号"] for row in exported] == [second["asset_id"], asset_id]
    assert [row["差异类型"] for row in exported] == ["未找到", "位置不符"]
    assert client.get(f"/api/assets/{asset_id}").json()["assigned_room_id"] == rooms["A102"]["id"]
