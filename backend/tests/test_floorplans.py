import sqlite3
from pathlib import Path

from app.database import init_schema
from app.main import create_app
from fastapi.testclient import TestClient

PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\x0f\x00\x01\x01\x01\x00"
    b"\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_floorplan_pins_survive_replacement_restart_and_removal(
    tmp_path: Path, authenticated_client_factory
):
    db_path = tmp_path / "floorplans.db"
    with authenticated_client_factory(create_app(db_path)) as client:
        rooms = {room["id"]: room for room in client.get("/api/rooms").json()}
        catalog = client.get("/api/assets").json()
        assets_by_floor: dict[int, list[dict]] = {}
        for asset in catalog:
            room = rooms.get(asset["assigned_room_id"])
            if room is not None:
                assets_by_floor.setdefault(room["floor_id"], []).append(asset)
        floor_id, assets = next(
            (floor_id, assets[:3])
            for floor_id, assets in assets_by_floor.items()
            if len(assets) >= 3
        )
        floor = next(
            floor for floor in client.get("/api/floors").json() if floor["id"] == floor_id
        )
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
                json={"asset_id": asset["asset_id"], "x": x, "y": y},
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

    with authenticated_client_factory(create_app(db_path)) as restarted:
        floorplan = restarted.get(f"/api/floors/{floor['id']}/floorplan").json()
        assert floorplan["image_name"] == "revised-floor.png"
        assert len(floorplan["pins"]) == 3
        moved_pin = next(pin for pin in floorplan["pins"] if pin["id"] == created[0]["id"])
        assert (moved_pin["x"], moved_pin["y"]) == (0.3125, 0.6875)
        image = restarted.get(floorplan["image_url"])
        assert image.content == PNG

        removed = restarted.delete(f"/api/floorplan-pins/{created[1]['id']}")
        assert removed.json() == {"removed": True, "pin_id": created[1]["id"]}
        asset_id = assets[1]["asset_id"]
        search = restarted.get("/api/assets", params={"q": asset_id}).json()
        assert [asset["asset_id"] for asset in search] == [asset_id]
        detail = restarted.get(f"/api/assets/{asset_id}")
        assert detail.status_code == 200
        asset_page = restarted.get(f"/assets/{asset_id}")
        assert asset_page.status_code == 200
        assert assets[1]["name"] in asset_page.text
        remaining = restarted.get(f"/api/floors/{floor['id']}/floorplan").json()
        assert len(remaining["pins"]) == 2


def test_legacy_room_pins_are_preserved_and_only_unambiguous_pins_migrate(tmp_path: Path):
    db_path = tmp_path / "legacy-floorplans.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE floors (id INTEGER PRIMARY KEY);
        CREATE TABLE floorplans (
            id INTEGER PRIMARY KEY,
            floor_id INTEGER NOT NULL REFERENCES floors(id)
        );
        CREATE TABLE rooms (
            id INTEGER PRIMARY KEY,
            room_code TEXT NOT NULL,
            room_name TEXT NOT NULL
        );
        CREATE TABLE room_assets (
            asset_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            serial_number TEXT NOT NULL DEFAULT '',
            assigned_room_id INTEGER REFERENCES rooms(id)
        );
        CREATE TABLE floorplan_pins (
            id INTEGER PRIMARY KEY,
            floorplan_id INTEGER NOT NULL REFERENCES floorplans(id),
            asset_id INTEGER NOT NULL REFERENCES rooms(id),
            x REAL NOT NULL,
            y REAL NOT NULL,
            UNIQUE(floorplan_id, asset_id)
        );
        INSERT INTO floors VALUES (1);
        INSERT INTO floorplans VALUES (1, 1);
        INSERT INTO rooms VALUES (10, 'R-10', 'Single-asset room'), (20, 'R-20', 'Ambiguous room');
        INSERT INTO room_assets VALUES
            ('EQ-10-001', 'One asset', 'Device', '', 10),
            ('EQ-20-001', 'First asset', 'Device', '', 20),
            ('EQ-20-002', 'Second asset', 'Device', '', 20);
        INSERT INTO floorplan_pins VALUES (1, 1, 10, 0.2, 0.3), (2, 1, 20, 0.7, 0.8);
        """
    )

    init_schema(conn)
    migrated = conn.execute(
        "SELECT asset_id, x, y FROM floorplan_pins ORDER BY id"
    ).fetchall()
    legacy = conn.execute(
        "SELECT room_id FROM floorplan_room_pins ORDER BY id"
    ).fetchall()
    assert [(row["asset_id"], row["x"], row["y"]) for row in migrated] == [
        ("EQ-10-001", 0.2, 0.3)
    ]
    assert [row["room_id"] for row in legacy] == [10, 20]
    conn.close()
