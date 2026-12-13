"""Asset model uploads and previews through the public and signed-in APIs."""

import json
import os
import struct
from html import unescape
from io import BytesIO
from pathlib import Path

import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from PIL import Image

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


@pytest.mark.parametrize("data", [ASCII_STL, BINARY_STL], ids=["ascii", "binary"])
def test_stl_previews_and_preserves_source(client, data):
    model = _upload(client, "panel.stl", data)
    assert model["format"] == "STL"
    assert model["triangle_count"] == 1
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
    _upload(client)
    source = (SAMPLES / "camera.ply").read_bytes()
    model = _upload(client, "camera.ply", source)
    assert model["format"] == "PLY"
    assert (
        model["thumbnail_url"]
        is model["preview_url"]
        is model["triangle_count"]
        is None
    )
    assert client.get(DETAIL).json()["model_preview"] == model
    assert client.get(model["download_url"]).content == source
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
