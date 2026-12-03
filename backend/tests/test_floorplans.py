from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\x0f\x00\x01\x01\x01\x00"
    b"\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_floorplan_pins_survive_replacement_restart_and_removal(tmp_path: Path):
    db_path = tmp_path / "floorplans.db"
    with TestClient(create_app(db_path)) as client:
        floor = client.get("/api/floors").json()[0]
        assets = client.get(f"/api/rooms?floor_id={floor['id']}").json()[:3]
        upload = client.post(
            f"/api/floors/{floor['id']}/floorplan",
            files={"file": ("synthetic-floor.png", PNG, "image/png")},
        )
        assert upload.status_code == 200
        assert upload.json()["image_replaced"] is False

        created = []
        for asset, (x, y) in zip(assets, ((0.125, 0.25), (0.5, 0.625), (0.875, 0.75))):
            response = client.post(
                f"/api/floors/{floor['id']}/floorplan/pins",
                json={"asset_id": asset["id"], "x": x, "y": y},
            )
            assert response.status_code == 201
            created.append(response.json())

        moved = client.put(
            f"/api/floorplan-pins/{created[0]['id']}",
            json={"x": 0.3125, "y": 0.6875},
        )
        assert (moved.json()["x"], moved.json()["y"]) == (0.3125, 0.6875)

        replacement = client.post(
            f"/api/floors/{floor['id']}/floorplan",
            files={"file": ("revised-floor.png", PNG, "image/png")},
        )
        assert replacement.json()["image_replaced"] is True
        assert len(replacement.json()["pins"]) == 3

    with TestClient(create_app(db_path)) as restarted:
        floorplan = restarted.get(f"/api/floors/{floor['id']}/floorplan").json()
        assert floorplan["image_name"] == "revised-floor.png"
        assert len(floorplan["pins"]) == 3
        moved_pin = next(pin for pin in floorplan["pins"] if pin["id"] == created[0]["id"])
        assert (moved_pin["x"], moved_pin["y"]) == (0.3125, 0.6875)
        image = restarted.get(floorplan["image_url"])
        assert image.content == PNG

        removed = restarted.delete(f"/api/floorplan-pins/{created[1]['id']}")
        assert removed.json() == {"removed": True, "pin_id": created[1]["id"]}
        assert restarted.get(f"/api/rooms/{assets[1]['id']}").status_code == 200
        remaining = restarted.get(f"/api/floors/{floor['id']}/floorplan").json()
        assert len(remaining["pins"]) == 2
