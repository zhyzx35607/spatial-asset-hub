from __future__ import annotations


def test_batch_move_updates_asset_list_stocktake_and_latest_history(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    source = rooms["STK-101"]
    target = rooms["A102"]
    asset_ids = ["EQ-STK-101-001", "EQ-STK-101-003", "EQ-STK-101-005"]
    payload = {
        "source_room_id": source["id"],
        "target_room_id": target["id"],
        "asset_ids": asset_ids,
    }

    denied = client.post(
        "/api/asset-movements",
        json=payload,
        headers={"X-Role": "requester"},
    )
    assert denied.status_code == 403

    moved = client.post(
        "/api/asset-movements",
        json=payload,
    )

    assert moved.status_code == 200
    result = moved.json()
    assert result["source_room"]["room_code"] == "STK-101"
    assert result["target_room"]["room_code"] == "A102"
    assert {asset["asset_id"] for asset in result["assets"]} == set(asset_ids)

    destination_assets = client.get(f"/api/assets?room_id={target['id']}").json()
    assert set(asset_ids) <= {asset["asset_id"] for asset in destination_assets}
    assert all(
        next(asset for asset in destination_assets if asset["asset_id"] == asset_id)["assigned_room_code"]
        == "A102"
        for asset_id in asset_ids
    )

    for asset_id in asset_ids:
        detail = client.get(f"/api/assets/{asset_id}").json()
        history = client.get(f"/api/assets/{asset_id}/movements").json()
        assert detail["assigned_room_id"] == target["id"]
        assert detail["latest_movement"]["source_room_code"] == "STK-101"
        assert detail["latest_movement"]["target_room_code"] == "A102"
        assert history[0]["id"] == detail["latest_movement"]["id"]
        assert history[0]["moved_at"] == result["moved_at"]

    stocktake = client.post(
        "/api/room-stocktakes", json={"room_id": target["id"]}
    )
    assert stocktake.status_code == 201
    expected_in_stocktake = {
        entry["asset_id"]
        for entry in stocktake.json()["entries"]
        if entry["is_expected"]
    }
    assert set(asset_ids) <= expected_in_stocktake


def test_stale_batch_is_atomic_and_history_orders_repeated_moves(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    source, target = rooms["STK-101"], rooms["A102"]
    source_asset = "EQ-STK-101-001"
    already_in_target = next(
        asset["asset_id"]
        for asset in client.get(f"/api/assets?room_id={target['id']}").json()
    )
    payload = {
        "source_room_id": source["id"],
        "target_room_id": target["id"],
        "asset_ids": [source_asset, already_in_target],
    }

    stale = client.post("/api/asset-movements", json=payload)
    assert stale.status_code == 409
    assert client.get(f"/api/assets/{source_asset}").json()["assigned_room_id"] == source["id"]
    assert client.get(f"/api/assets/{source_asset}/movements").json() == []

    assert client.post(
        "/api/asset-movements",
        json={**payload, "asset_ids": [source_asset]},
    ).status_code == 200
    moved_back = client.post(
        "/api/asset-movements",
        json={
            "source_room_id": target["id"],
            "target_room_id": source["id"],
            "asset_ids": [source_asset],
        },
    )
    assert moved_back.status_code == 200

    history = client.get(f"/api/assets/{source_asset}/movements").json()
    detail = client.get(f"/api/assets/{source_asset}").json()
    assert [(item["source_room_code"], item["target_room_code"]) for item in history] == [
        ("A102", "STK-101"),
        ("STK-101", "A102"),
    ]
    assert detail["latest_movement"]["id"] == history[0]["id"]
