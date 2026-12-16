"""Asset model uploads and previews through the public and signed-in APIs."""

import json
import os
import sqlite3
import struct
from html import unescape
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from app.database import db_session, init_schema
from app.main import create_app
from app.seed import seed_demo_data
from fastapi.testclient import TestClient
from PIL import Image

from spatial_asset_hub.asset_models import backfill_model_spatial_metadata
from spatial_asset_hub.asset_models.geometry import build_preview

SAMPLES = Path(__file__).resolve().parents[1] / "sample_data" / "models"
ASSET = "EQ-STK-101-003"
DETAIL = f"/api/assets/{ASSET}"
QUAD = b"v 0 0 0\nv 2 0 0\nv 2 1 0\nv 0 1 0\nf 1 2 3 4\n"
ASCII_STL = b"""solid panel
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 1 0 0
    vertex 0 1 0
  endloop
endfacet
endsolid panel
"""
BINARY_STL = struct.pack(
    "<80sI12fH", b"solid binary panel", 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0
)


def _upload(client, name="panel.obj", data=QUAD, status=200):
    result = client.put(f"{DETAIL}/model", files={"file": (name, data)})
    assert result.status_code == status, result.text
    return result.json()


def _png_size(client, url):
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    with Image.open(BytesIO(response.content)) as image:
        assert image.format == "PNG"
        assert any(low < high for low, high in image.convert("RGB").getextrema())
        return image.size


def _assert_spatial_metadata(model, expected_dimensions):
    assert model["dimensions"] == pytest.approx(expected_dimensions)
    assert model["unit_label"] == "模型单位（文件未声明物理单位）"
    assert len(model["box_corners"]) == 8
    for corner in model["box_corners"]:
        assert len(corner) == 2
        screen_x, screen_y = corner
        assert 0 <= screen_x < 720
        assert 0 <= screen_y < 540


@pytest.mark.parametrize(
    ("scale", "translation", "expected_dimensions"),
    [
        ((1.0, 1.0, 1.0), (0.0, 0.0, 0.0), (2.0, 3.0, 4.0)),
        ((1.0, 1.0, 1.0), (-8.0, -4.0, -3.0), (2.0, 3.0, 4.0)),
        ((3.0, 0.5, -2.0), (-8.0, -4.0, 5.0), (6.0, 1.5, 8.0)),
    ],
    ids=["original", "negative-translation", "baked-nonuniform-mirrored-scale"],
)
def test_obj_dimensions_and_bounding_box_corners_keep_baked_scale_and_fit_view(
    scale, translation, expected_dimensions
):
    vertices = (
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 3.0, 0.0),
        (0.0, 3.0, 0.0),
        (0.0, 0.0, 4.0),
        (2.0, 0.0, 4.0),
        (2.0, 3.0, 4.0),
        (0.0, 3.0, 4.0),
    )
    source = (
        "".join(
            "v "
            + " ".join(
                str(point[axis] * scale[axis] + translation[axis]) for axis in range(3)
            )
            + "\n"
            for point in vertices
        ).encode()
        + b"""f 1 4 3 2
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
"""
    )

    preview = build_preview("scaled-box.obj", source)

    assert preview.triangle_count == 12
    assert preview.dimensions == expected_dimensions
    assert len(preview.box_corners) == 8
    assert len({tuple(corner) for corner in preview.box_corners}) == 8
    for screen_x, screen_y in preview.box_corners:
        assert 0 <= screen_x < 720
        assert 0 <= screen_y < 540


def test_workstation_obj_reports_known_dimensions():
    source = (SAMPLES / "workstation.obj").read_bytes()

    preview = build_preview("workstation.obj", source)

    assert preview.dimensions == pytest.approx((5.0, 2.85, 3.4))


def test_unreferenced_obj_vertices_do_not_affect_degeneracy_filtering():
    source = b"""v 0 0 0
v 1 0 0
v 0 1 0
v 1000000000 1000000000 1000000000
f 1 2 3
"""

    preview = build_preview("triangle.obj", source)

    assert preview.triangle_count == 1
    assert preview.dimensions == (1.0, 1.0, 0.0)


def test_spatial_backfill_regenerates_existing_preview_images():
    source = b"""v 0 0 0
v 2 0 0
v 1 1 2
f 1 2 3
"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """CREATE TABLE asset_models (
               id INTEGER PRIMARY KEY,
               filename TEXT NOT NULL,
               triangle_count INTEGER,
               thumbnail_png BLOB,
               preview_png BLOB,
               spatial_metadata_json TEXT,
               original BLOB NOT NULL
           )"""
    )
    conn.execute(
        """INSERT INTO asset_models
           (id, filename, triangle_count, thumbnail_png, preview_png, original)
           VALUES (1, 'triangle.obj', 1, ?, ?, ?)""",
        (b"stale thumbnail", b"stale preview", source),
    )

    backfill_model_spatial_metadata(conn)

    row = conn.execute(
        "SELECT thumbnail_png, preview_png, spatial_metadata_json FROM asset_models WHERE id = 1"
    ).fetchone()
    expected = build_preview("triangle.obj", source)
    assert row["thumbnail_png"] == expected.thumbnail_png
    assert row["preview_png"] == expected.preview_png
    assert json.loads(row["spatial_metadata_json"]) == {
        "dimensions": list(expected.dimensions),
        "box_corners": [list(corner) for corner in expected.box_corners],
    }
    conn.close()


def test_obj_survives_restart_and_matches_all_asset_views(
    tmp_path, authenticated_client_factory
):
    db_path = tmp_path / "models.db"
    source = (SAMPLES / "workstation.obj").read_bytes()
    with authenticated_client_factory(create_app(db_path)) as admin:
        assert admin.get(DETAIL).json()["model_preview"] is None
        model = _upload(admin, "workstation.obj", source)
        assert model["filename"] == "workstation.obj"
        assert model["format"] == "OBJ"
        assert model["triangle_count"] > 0
        _assert_spatial_metadata(model, (5.0, 2.85, 3.4))
        assert len({tuple(corner) for corner in model["box_corners"]}) == 8

    with db_session(db_path) as conn:
        stored = conn.execute(
            "SELECT spatial_metadata_json FROM asset_models WHERE asset_id = ?",
            (ASSET,),
        ).fetchone()
        assert json.loads(stored["spatial_metadata_json"]) == {
            "dimensions": model["dimensions"],
            "box_corners": model["box_corners"],
        }

    with authenticated_client_factory(create_app(db_path, seed=False)) as client:
        detail = client.get(DETAIL).json()
        assert detail["model_preview"] == model
        checkout = "/api/equipment-checkout/assets"
        assert (
            client.get(f"{checkout}/{ASSET}").json()["asset"]["model_preview"] == model
        )
        room = client.get(f"/api/rooms/{detail['assigned_room_id']}/inventory").json()
        for rows in (
            client.get("/api/assets").json(),
            client.get(checkout).json(),
            room["assets"],
        ):
            previews = {row["asset_id"]: row["model_preview"] for row in rows}
            assert previews[ASSET] == model
            assert previews["EQ-STK-101-005"] is None
        page = unescape(client.get(f"/assets/{ASSET}").text)
        assert model["preview_url"] in page
        assert model["download_url"] in page
        download = client.get(model["download_url"])
        assert download.headers["content-disposition"].startswith("attachment")
        assert download.content == source
        thumb = _png_size(client, model["thumbnail_url"])
        assert _png_size(client, model["preview_url"])[0] > thumb[0]


@pytest.mark.parametrize(
    ("filename", "source", "expected_dimensions"),
    [
        ("legacy.obj", QUAD, (2.0, 1.0, 0.0)),
        ("legacy.stl", ASCII_STL, (1.0, 1.0, 0.0)),
        ("legacy.stl", BINARY_STL, (1.0, 1.0, 0.0)),
    ],
    ids=["obj", "ascii-stl", "binary-stl"],
)
def test_startup_migrates_legacy_model_table_and_backfills_spatial_metadata_once(
    tmp_path,
    authenticated_client_factory,
    monkeypatch,
    filename,
    source,
    expected_dimensions,
):
    db_path = tmp_path / "legacy-models.db"
    preview = build_preview(filename, source)
    unsupported_asset = "EQ-STK-101-005"
    unsupported_source = (SAMPLES / "camera.ply").read_bytes()
    with db_session(db_path) as conn:
        init_schema(conn)
        seed_demo_data(conn)
        conn.execute("DROP TABLE asset_models")
        conn.execute(
            """CREATE TABLE asset_models (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   asset_id TEXT NOT NULL UNIQUE
                       REFERENCES room_assets(asset_id) ON DELETE CASCADE,
                   filename TEXT NOT NULL,
                   triangle_count INTEGER,
                   thumbnail_png BLOB,
                   preview_png BLOB,
                   original BLOB NOT NULL
               )"""
        )
        conn.executemany(
            """INSERT INTO asset_models
                   (id, asset_id, filename, triangle_count,
                    thumbnail_png, preview_png, original)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    17,
                    ASSET,
                    filename,
                    preview.triangle_count,
                    preview.thumbnail_png,
                    preview.preview_png,
                    source,
                ),
                (
                    18,
                    unsupported_asset,
                    "camera.ply",
                    None,
                    None,
                    None,
                    unsupported_source,
                ),
            ],
        )
        assert "spatial_metadata_json" not in {
            row["name"] for row in conn.execute("PRAGMA table_info(asset_models)")
        }

    backfill_preview = Mock(wraps=build_preview)
    monkeypatch.setattr(
        "spatial_asset_hub.asset_models.build_preview", backfill_preview
    )
    with authenticated_client_factory(create_app(db_path, seed=False)) as client:
        model = client.get(DETAIL).json()["model_preview"]
        _assert_spatial_metadata(model, expected_dimensions)
        assert model["box_corners"] == [list(corner) for corner in preview.box_corners]
        assert model["triangle_count"] == preview.triangle_count
        assert model["download_url"] == "/api/asset-models/17/download"
        assert client.get(model["download_url"]).content == source
        assert client.get(model["thumbnail_url"]).content == preview.thumbnail_png
        assert client.get(model["preview_url"]).content == preview.preview_png
        unsupported = client.get(f"/api/assets/{unsupported_asset}").json()[
            "model_preview"
        ]
        assert unsupported["dimensions"] is None
        assert unsupported["box_corners"] is None
        assert unsupported["unit_label"] is None
        assert client.get(unsupported["download_url"]).content == unsupported_source
        backfill_preview.assert_called_once_with(filename, source)

    with db_session(db_path) as conn:
        stored = conn.execute(
            "SELECT spatial_metadata_json FROM asset_models WHERE id = 17"
        ).fetchone()
        assert json.loads(stored["spatial_metadata_json"]) == {
            "dimensions": model["dimensions"],
            "box_corners": model["box_corners"],
        }
        assert (
            conn.execute(
                "SELECT spatial_metadata_json FROM asset_models WHERE id = 18"
            ).fetchone()["spatial_metadata_json"]
            is None
        )

    with authenticated_client_factory(create_app(db_path, seed=False)) as client:
        assert client.get(DETAIL).json()["model_preview"] == model
        backfill_preview.assert_called_once_with(filename, source)


def test_asset_listing_and_detail_views_do_not_reparse_stored_models(
    client, monkeypatch
):
    model = _upload(client)
    room_id = client.get(DETAIL).json()["assigned_room_id"]

    def unexpected_reparse(*_args, **_kwargs):
        raise AssertionError("Asset views must use stored metadata, not parse models.")

    for target in (
        "spatial_asset_hub.asset_models.build_preview",
        "spatial_asset_hub.asset_models.api.build_preview",
        "spatial_asset_hub.asset_models.geometry._parse_model",
    ):
        monkeypatch.setattr(target, unexpected_reparse)

    checkout = "/api/equipment-checkout/assets"
    assert client.get(DETAIL).json()["model_preview"] == model
    assert client.get(f"{checkout}/{ASSET}").json()["asset"]["model_preview"] == model
    room = client.get(f"/api/rooms/{room_id}/inventory").json()
    for rows in (
        client.get("/api/assets").json(),
        client.get(checkout).json(),
        room["assets"],
    ):
        assert (
            next(row for row in rows if row["asset_id"] == ASSET)["model_preview"]
            == model
        )


@pytest.mark.parametrize("data", [ASCII_STL, BINARY_STL], ids=["ascii", "binary"])
def test_stl_previews_and_preserves_source(client, data):
    model = _upload(client, "panel.stl", data)
    assert model["format"] == "STL"
    assert model["triangle_count"] == 1
    _assert_spatial_metadata(model, (1.0, 1.0, 0.0))
    assert build_preview("panel.stl", data).dimensions == (1.0, 1.0, 0.0)
    _png_size(client, model["preview_url"])
    assert client.get(model["download_url"]).content == data


def test_rejected_uploads_do_not_replace_the_existing_model(client):
    original = _upload(client)
    assert original["triangle_count"] == 2
    for name, data in (
        ("empty.obj", b""),
        ("bad-index.obj", QUAD.replace(b"3 4", b"3 99")),
        ("nonfinite.obj", QUAD.replace(b"2 1", b"nan 1")),
        ("degenerate.obj", b"v 0 0 0\nv 1 1 1\nv 2 2 2\nf 1 2 3\n"),
        ("truncated.stl", BINARY_STL[:-1]),
    ):
        _upload(client, name, data, 422)
    _upload(client, "large.obj", b"x" * (10 * 1024**2 + 1), 413)
    missing = client.put(
        "/api/assets/UNKNOWN/model", files={"file": ("panel.obj", QUAD)}
    )
    assert missing.status_code == 404
    assert client.get(DETAIL).json()["model_preview"] == original
    assert client.get(original["download_url"]).content == QUAD
    _png_size(client, original["thumbnail_url"])


def test_unsupported_ply_replaces_preview_with_download_and_explanation(client):
    original = _upload(client)
    _assert_spatial_metadata(original, (2.0, 1.0, 0.0))
    source = (SAMPLES / "camera.ply").read_bytes()
    model = _upload(client, "camera.ply", source)
    assert model["format"] == "PLY"
    assert (
        model["thumbnail_url"]
        is model["preview_url"]
        is model["triangle_count"]
        is model["dimensions"]
        is model["box_corners"]
        is model["unit_label"]
        is None
    )
    with db_session(client.app.state.db_path) as conn:
        assert (
            conn.execute(
                "SELECT spatial_metadata_json FROM asset_models WHERE asset_id = ?",
                (ASSET,),
            ).fetchone()["spatial_metadata_json"]
            is None
        )
    assert client.get(DETAIL).json()["model_preview"] == model
    assert client.get(model["download_url"]).content == source
    assert client.get(original["thumbnail_url"]).status_code == 404
    assert client.get(original["preview_url"]).status_code == 404
    assert client.get(original["download_url"]).status_code == 404
    assert "暂不支持预览" in client.get(f"/assets/{ASSET}").text


def test_only_thumbnail_is_public_and_only_managers_or_admins_can_upload(
    tmp_path, authenticated_client_factory, monkeypatch
):
    users = json.loads(os.environ["SPATIAL_HUB_AUTH_USERS_JSON"])
    users["manager.test"] = {"role": "manager", "password": "synthetic-manager-pass"}
    monkeypatch.setenv("SPATIAL_HUB_AUTH_USERS_JSON", json.dumps(users))
    app = create_app(tmp_path / "model-access.db")
    with authenticated_client_factory(
        app, "manager.test", "synthetic-manager-pass"
    ) as manager:
        model = _upload(manager)
        _png_size(manager, model["preview_url"])
        assert manager.get(model["download_url"]).content == QUAD

    with TestClient(app) as anonymous:
        assert (
            anonymous.get("/api/assets", params={"id": ASSET}).json()[0][
                "model_preview"
            ]
            == model
        )
        _png_size(anonymous, model["thumbnail_url"])
        assert anonymous.get(model["preview_url"]).status_code == 401
        assert anonymous.get(model["download_url"]).status_code == 401
        _upload(anonymous, status=401)

    for role in ("requester", "auditor"):
        with authenticated_client_factory(
            app, f"{role}.test", f"synthetic-{role}-pass"
        ) as reader:
            _png_size(reader, model["preview_url"])
            assert reader.get(model["download_url"]).content == QUAD
            _upload(reader, status=403)


def test_room_model_batch_download_exports_selected_room_assets_and_manifest(client):
    room = next(
        room for room in client.get("/api/rooms").json()
        if room["room_code"] == "STK-101"
    )
    selected_asset = "EQ-STK-101-001"
    unselected_asset = "EQ-STK-101-005"
    source = QUAD
    for asset_id in (selected_asset, unselected_asset):
        response = client.put(
            f"/api/assets/{asset_id}/model",
            files={"file": (f"{asset_id}.obj", source)},
        )
        assert response.status_code == 200, response.text

    response = client.post(
        f"/api/rooms/{room['id']}/model-files/batch-download",
        json={"asset_ids": [selected_asset, "EQ-STK-101-002"]},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as archive:
        names = archive.namelist()
        model_names = [name for name in names if name != "导出说明.json"]
        assert len(model_names) == 1
        assert selected_asset in model_names[0]
        assert unselected_asset not in "\n".join(names)
        assert archive.read(model_names[0]) == source
        manifest = json.loads(archive.read("导出说明.json"))

    assets = {item["asset_id"]: item for item in manifest["assets"]}
    assert manifest["room_id"] == room["id"]
    assert assets[selected_asset]["status"] == "已导出"
    assert assets[selected_asset]["archive_filename"] == model_names[0]
    assert assets["EQ-STK-101-002"]["status"] == "模型不存在"
    assert assets["EQ-STK-101-002"]["archive_filename"] is None


def test_room_model_batch_download_rejects_empty_unknown_and_other_room_assets(client):
    room = next(
        room for room in client.get("/api/rooms").json()
        if room["room_code"] == "STK-101"
    )
    endpoint = f"/api/rooms/{room['id']}/model-files/batch-download"
    valid_asset = "EQ-STK-101-001"

    empty = client.post(endpoint, json={"asset_ids": []})
    assert empty.status_code == 400
    assert "至少选择" in empty.json()["detail"]

    missing_model = client.post(endpoint, json={"asset_ids": ["EQ-STK-101-002"]})
    assert missing_model.status_code == 404
    assert "没有可下载的模型原文件" in missing_model.json()["detail"]

    unknown = client.post(endpoint, json={"asset_ids": [valid_asset, "UNKNOWN"]})
    assert unknown.status_code == 400
    assert "不存在或当前未关联" in unknown.json()["detail"]

    other_room = client.post(endpoint, json={"asset_ids": [valid_asset, "EQ-A102-001"]})
    assert other_room.status_code == 400
    assert "不存在或当前未关联" in other_room.json()["detail"]

    nonexistent_room = client.post(
        "/api/rooms/999999/model-files/batch-download",
        json={"asset_ids": [valid_asset]},
    )
    assert nonexistent_room.status_code == 404
    assert nonexistent_room.json()["detail"] == "房间不存在。"


def test_room_model_batch_download_requires_login_and_allows_reader_roles(
    tmp_path, authenticated_client_factory, monkeypatch
):
    users = json.loads(os.environ["SPATIAL_HUB_AUTH_USERS_JSON"])
    users["manager.test"] = {"role": "manager", "password": "synthetic-manager-pass"}
    monkeypatch.setenv("SPATIAL_HUB_AUTH_USERS_JSON", json.dumps(users))
    app = create_app(tmp_path / "room-model-batch-access.db")
    room_asset = "EQ-STK-101-001"
    with authenticated_client_factory(app) as admin:
        room = next(
            room for room in admin.get("/api/rooms").json()
            if room["room_code"] == "STK-101"
        )
        uploaded = admin.put(
            f"/api/assets/{room_asset}/model",
            files={"file": ("panel.obj", QUAD)},
        )
        assert uploaded.status_code == 200, uploaded.text

    endpoint = f"/api/rooms/{room['id']}/model-files/batch-download"
    payload = {"asset_ids": [room_asset]}
    with TestClient(app) as anonymous:
        assert anonymous.post(endpoint, json=payload).status_code == 401

    for role in ("admin", "manager", "requester", "auditor"):
        with authenticated_client_factory(
            app, f"{role}.test", f"synthetic-{role}-pass"
        ) as reader:
            response = reader.post(endpoint, json=payload)
            assert response.status_code == 200, response.text
            with ZipFile(BytesIO(response.content)) as archive:
                model_name = next(
                    name for name in archive.namelist() if name != "导出说明.json"
                )
                assert archive.read(model_name) == QUAD
