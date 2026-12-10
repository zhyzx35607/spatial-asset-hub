from pathlib import Path

from app.main import create_app

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\x0f\x00\x01\x01\x01\x00"
    b"\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
)
REPLACEMENT_IMAGE = b"\xff\xd8\xffrevised floor plan"


def test_floorplan_map_writes_require_admin_or_manager(
    tmp_path: Path, authenticated_client_factory
):
    app = create_app(tmp_path / "floorplan-access.db")
    with authenticated_client_factory(
        app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        room_id = next(
            asset["assigned_room_id"]
            for asset in requester.get("/api/assets").json()
            if asset["assigned_room_id"] is not None
        )
        map_url = f"/api/rooms/{room_id}/floorplan-map"
        assert requester.post(
            map_url, files={"file": ("space.png", PNG, "image/png")}
        ).status_code == 403
        assert requester.post(
            f"{map_url}/pins", json={"asset_id": "asset", "x": 0.2, "y": 0.3}
        ).status_code == 403
        assert requester.put(
            "/api/floorplan-map-pins/1", json={"x": 0.5, "y": 0.5}
        ).status_code == 403
        assert requester.delete("/api/floorplan-map-pins/1").status_code == 403


def test_room_floorplan_upload_pin_lifecycle_and_asset_link(
    tmp_path: Path, authenticated_client_factory
):
    db_path = tmp_path / "room-floorplan.db"
    with authenticated_client_factory(create_app(db_path)) as client:
        catalog = client.get("/api/assets").json()
        by_room: dict[int, list[dict]] = {}
        for asset in catalog:
            if asset["assigned_room_id"] is not None:
                by_room.setdefault(asset["assigned_room_id"], []).append(asset)
        room_id, room_assets = next(
            (room_id, assets)
            for room_id, assets in by_room.items()
            if len(assets) >= 2
        )
        other_asset = next(
            asset for asset in catalog
            if asset["assigned_room_id"] is not None
            and asset["assigned_room_id"] != room_id
        )

        map_url = f"/api/rooms/{room_id}/floorplan-map"
        first = client.post(
            map_url,
            files={"file": ("space.png", PNG, "image/png")},
        )
        assert first.status_code == 200
        assert first.json()["image_replaced"] is False
        uploaded = client.get(map_url).json()
        assert uploaded["image_name"] == "space.png"
        assert uploaded["pins"] == []
        assert client.post(
            f"{map_url}/pins",
            json={"asset_id": other_asset["asset_id"], "x": 0.2, "y": 0.3},
        ).status_code == 422
        assert client.post(
            f"{map_url}/pins",
            json={"asset_id": "missing-asset", "x": 0.2, "y": 0.3},
        ).status_code == 404

        pin = client.post(
            f"{map_url}/pins",
            json={"asset_id": room_assets[0]["asset_id"], "x": 0.2, "y": 0.3},
        )
        assert pin.status_code == 201
        pin = pin.json()
        assert pin["asset"]["asset_url"] == f"/assets/{room_assets[0]['asset_id']}"
        assert client.get(f"/api/assets/{room_assets[0]['asset_id']}").status_code == 200
        detail_page = client.get(pin["asset"]["asset_url"])
        assert detail_page.status_code == 200
        assert room_assets[0]["name"] in detail_page.text

        moved = client.put(
            f"/api/floorplan-map-pins/{pin['id']}",
            json={"x": 0.7, "y": 0.8},
        )
        assert (moved.json()["x"], moved.json()["y"]) == (0.7, 0.8)
        replacement = client.post(
            map_url,
            files={"file": ("revised.jpg", REPLACEMENT_IMAGE, "image/jpeg")},
        )
        assert replacement.json()["image_replaced"] is True
        assert len(replacement.json()["pins"]) == 1

    with authenticated_client_factory(create_app(db_path)) as restarted:
        room_map = restarted.get(map_url).json()
        assert room_map["image_name"] == "revised.jpg"
        assert restarted.get(room_map["image_url"]).content == REPLACEMENT_IMAGE
        pin = room_map["pins"][0]
        assert (pin["x"], pin["y"]) == (0.7, 0.8)
        assert restarted.delete(f"/api/floorplan-map-pins/{pin['id']}").json() == {
            "removed": True,
            "pin_id": pin["id"],
        }
        assert restarted.get(map_url).json()["pins"] == []
        restarted.cookies.clear()
        assert restarted.get(map_url).status_code == 401
        assert restarted.get(room_map["image_url"]).status_code == 401
