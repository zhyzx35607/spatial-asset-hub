from __future__ import annotations

from datetime import date, timedelta


def test_room_inventory_combines_room_assets_loans_and_open_maintenance(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    room = rooms["STK-101"]
    asset_ids = [f"EQ-STK-101-{number:03d}" for number in range(1, 6)]

    overdue = client.post(
        f"/api/equipment-checkout/assets/{asset_ids[0]}/checkout",
        json={"borrower": "示例借用人", "due_date": (date.today() - timedelta(days=1)).isoformat()},
    )
    assert overdue.status_code == 201

    response = client.get(f"/api/rooms/{room['id']}/inventory")
    assert response.status_code == 200
    inventory = response.json()
    assets = {asset["asset_id"]: asset for asset in inventory["assets"]}
    assert set(assets) == set(asset_ids)
    assert inventory["room"]["room_code"] == "STK-101"
    assert inventory["counts"]["total"] == 5
    assert inventory["counts"]["checked_out"] == 2
    assert inventory["counts"]["available"] == 3
    assert inventory["counts"]["maintenance"] == 1
    assert inventory["counts"]["overdue"] == 1
    assert inventory["counts"]["upcoming"] == 1

    assert assets[asset_ids[0]]["availability"] == "checked_out"
    assert assets[asset_ids[0]]["current_holder"] == "示例借用人"
    assert assets[asset_ids[0]]["borrower"] == "示例借用人"
    assert assets[asset_ids[0]]["due_status"] == "overdue"
    assert assets[asset_ids[0]]["checkout_due_date"] == (date.today() - timedelta(days=1)).isoformat()
    assert assets[asset_ids[1]]["availability"] == "checked_out"
    assert assets[asset_ids[1]]["due_status"] == "upcoming"
    assert assets[asset_ids[1]]["borrower"]
    assert assets[asset_ids[3]]["maintenance_status"] == "pending"
    assert assets[asset_ids[3]]["maintenance_order_id"]
    assert assets[asset_ids[2]]["due_status"] == "none"

    for status, expected_ids in (
        ("checked_out", {asset_ids[0], asset_ids[1]}),
        ("overdue", {asset_ids[0]}),
        ("upcoming", {asset_ids[1]}),
        ("maintenance", {asset_ids[3]}),
        # Availability is the checkout facet; pending maintenance remains a
        # separate status and may overlap with an asset that is not checked out.
        ("available", {asset_ids[2], asset_ids[3], asset_ids[4]}),
    ):
        filtered = client.get(f"/api/rooms/{room['id']}/inventory", params={"status": status})
        assert filtered.status_code == 200
        assert {asset["asset_id"] for asset in filtered.json()["assets"]} == expected_ids

    detail_url = assets[asset_ids[3]]["asset_url"]
    assert detail_url
    assert client.get(detail_url).status_code == 200


def test_room_inventory_rejects_unknown_room_and_filter(client):
    assert client.get("/api/rooms/999999/inventory").status_code == 404
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    response = client.get(
        f"/api/rooms/{rooms['STK-101']['id']}/inventory", params={"status": "unknown"}
    )
    assert response.status_code == 422


def test_room_inventory_exposes_asset_tags(client):
    rooms = {room["room_code"]: room for room in client.get("/api/rooms").json()}
    asset_id = "EQ-STK-101-001"
    saved = client.patch(
        f"/api/assets/{asset_id}/tags",
        json={"tags": ["  calibration  ", "fragile", "calibration"]},
    )
    assert saved.status_code == 200

    response = client.get(f"/api/rooms/{rooms['STK-101']['id']}/inventory")
    assert response.status_code == 200
    assets = {asset["asset_id"]: asset for asset in response.json()["assets"]}
    assert assets[asset_id]["tags"] == ["calibration", "fragile"]
