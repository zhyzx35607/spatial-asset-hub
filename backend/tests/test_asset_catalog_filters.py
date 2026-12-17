from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from app.database import db_session


def test_asset_catalog_filters_by_type_and_tag_combined(client):
    first_asset = "EQ-A105-001"
    second_asset = "EQ-A105-002"
    third_asset = "EQ-A102-001"
    for asset_id, tags in (
        (first_asset, ["calibration", "fragile"]),
        (second_asset, ["fragile"]),
        (third_asset, ["calibration"]),
    ):
        response = client.patch(f"/api/assets/{asset_id}/tags", json={"tags": tags})
        assert response.status_code == 200

    unfiltered = client.get("/api/assets")
    assert unfiltered.status_code == 200
    all_asset_ids = [asset["asset_id"] for asset in unfiltered.json()]

    by_type = client.get("/api/assets", params={"asset_type": "Workstation"})
    assert [asset["asset_id"] for asset in by_type.json()] == [first_asset]

    by_tag = client.get("/api/assets", params={"tag": "fragile"})
    assert [asset["asset_id"] for asset in by_tag.json()] == [first_asset, second_asset]

    combined = client.get(
        "/api/assets",
        params={"asset_type": "Workstation", "tag": "fragile"},
    )
    assert [asset["asset_id"] for asset in combined.json()] == [first_asset]

    unmatched = client.get(
        "/api/assets",
        params={"asset_type": "Thermal camera", "tag": "calibration"},
    )
    assert unmatched.json() == []

    assert [asset["asset_id"] for asset in client.get("/api/assets").json()] == all_asset_ids


def test_asset_catalog_filter_values_are_exact_and_blank_filters_are_ignored(client):
    asset_id = "EQ-A105-001"
    assert client.patch(
        f"/api/assets/{asset_id}/tags", json={"tags": ["calibration-kit"]}
    ).status_code == 200

    assert client.get("/api/assets", params={"asset_type": "workstation"}).json() == []
    assert client.get("/api/assets", params={"asset_type": "Work"}).json() == []
    assert client.get("/api/assets", params={"tag": "calibration"}).json() == []
    assert client.get("/api/assets", params={"tag": "CALIBRATION-KIT"}).json() == []

    blank_filters = client.get("/api/assets", params={"asset_type": " ", "tag": " "})
    unfiltered = client.get("/api/assets")
    assert [asset["asset_id"] for asset in blank_filters.json()] == [
        asset["asset_id"] for asset in unfiltered.json()
    ]


def test_asset_catalog_filter_values_reject_excessive_lengths(client):
    for parameter in ("asset_type", "tag"):
        response = client.get("/api/assets", params={parameter: "x" * 101})

        assert response.status_code == 422


def test_asset_catalog_tag_filter_ignores_invalid_or_non_array_json(client):
    malformed_tags = "{invalid json"
    scalar_tags = '"calibration"'
    object_tags = '{"label":"calibration"}'
    with sqlite3.connect(client.app.state.db_path) as conn:
        conn.executemany(
            "UPDATE room_assets SET tags = ? WHERE asset_id = ?",
            [
                (malformed_tags, "EQ-A105-001"),
                (scalar_tags, "EQ-A105-002"),
                (object_tags, "EQ-A102-001"),
            ],
        )

    filtered = client.get("/api/assets", params={"tag": "calibration"})

    assert filtered.status_code == 200
    assert filtered.json() == []
    assert all(asset["tags"] == [] for asset in client.get("/api/assets").json())


def test_asset_catalog_filters_combine_with_existing_query_parameters(client):
    asset_id = "EQ-A105-001"
    assert client.patch(
        f"/api/assets/{asset_id}/tags", json={"tags": ["fragile"]}
    ).status_code == 200
    asset = client.get(f"/api/assets/{asset_id}").json()
    filters = {
        "asset_type": "  Workstation  ",
        "tag": "  fragile  ",
        "q": asset["serial_number"],
        "room_id": asset["assigned_room_id"],
        "id": asset_id,
        "warranty_status": asset["warranty_status"],
    }

    filtered = client.get("/api/assets", params=filters)

    assert filtered.status_code == 200
    assert [item["asset_id"] for item in filtered.json()] == [asset_id]

    for changed_filter in (
        {"q": "no matching asset"},
        {"id": "EQ-A105-002"},
        {"room_id": 999999},
    ):
        unmatched = client.get("/api/assets", params={**filters, **changed_filter})
        assert unmatched.status_code == 200
        assert unmatched.json() == []


def test_asset_creation_commits_before_database_dependency_cleanup(client, monkeypatch):
    asset_id = "FILTER-COMMITTED"

    @contextmanager
    def checked_session(db_path):
        with db_session(db_path) as conn:
            yield conn
            with sqlite3.connect(db_path) as observer:
                assert observer.execute(
                    "SELECT name FROM room_assets WHERE asset_id = ?", (asset_id,)
                ).fetchone() == ("创建后立即可用",)

    monkeypatch.setattr("app.main.db_session", checked_session)

    created = client.post(
        "/api/assets",
        json={"asset_id": asset_id, "name": "创建后立即可用", "asset_type": "检测设备"},
    )

    assert created.status_code == 201
    assert created.json()["asset_id"] == asset_id


def test_asset_catalog_filters_handle_unicode_and_sql_special_characters(client):
    asset_id = "FILTER-UNICODE"
    asset_type = "精密检测设备"
    tag = "校准 / O'Reilly_100%"
    assert client.post(
        "/api/assets",
        json={"asset_id": asset_id, "name": "校准仪", "asset_type": asset_type},
    ).status_code == 201
    assert client.patch(
        f"/api/assets/{asset_id}/tags", json={"tags": [tag]}
    ).status_code == 200

    filtered = client.get("/api/assets", params={"asset_type": asset_type, "tag": tag})

    assert filtered.status_code == 200
    assert [item["asset_id"] for item in filtered.json()] == [asset_id]
    for filters in ({"tag": "%' OR 1=1 --"}, {"asset_type": "' OR 1=1 --"}):
        unmatched = client.get("/api/assets", params=filters)
        assert unmatched.status_code == 200
        assert unmatched.json() == []


def test_asset_catalog_filters_are_applied_before_result_limit(client):
    asset_id = "ZZ-FILTER-MATCH"
    with sqlite3.connect(client.app.state.db_path) as conn:
        conn.executemany(
            """INSERT INTO room_assets (asset_id, name, asset_type, tags)
               VALUES (?, ?, ?, ?)""",
            [
                (f"FILTER-{index:04d}", "Unfiltered asset", "Other", "[]")
                for index in range(501)
            ],
        )
        conn.execute(
            """INSERT INTO room_assets (asset_id, name, asset_type, tags)
               VALUES (?, ?, ?, ?)""",
            (asset_id, "Filtered asset", "Unique filter type", '["unique-filter-tag"]'),
        )

    unfiltered = client.get("/api/assets")
    filtered = client.get(
        "/api/assets",
        params={"asset_type": "Unique filter type", "tag": "unique-filter-tag"},
    )

    assert unfiltered.status_code == 200
    assert len(unfiltered.json()) == 500
    assert asset_id not in {asset["asset_id"] for asset in unfiltered.json()}
    assert filtered.status_code == 200
    assert [asset["asset_id"] for asset in filtered.json()] == [asset_id]

