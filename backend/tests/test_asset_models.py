"""Asset model uploads and previews through the public and signed-in APIs."""

import json
import os
import sqlite3
import struct
from html import unescape
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from app.main import create_app
from app.database import create_connection, init_schema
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


def _upload_gltf(
    client,
    source,
    dependencies=(),
    *,
    filename="offline.gltf",
    dependency_paths=None,
    status=200,
):
    files = [("file", (filename, source, "model/gltf+json"))]
    for path, content in dependencies:
        files.append(("dependencies", (Path(path).name, content, "application/octet-stream")))
    form = {}
    if dependency_paths is None and dependencies:
        dependency_paths = [path for path, _content in dependencies]
    if dependency_paths is not None:
        form["dependency_paths"] = json.dumps(dependency_paths)
    result = client.put(f"{DETAIL}/model", files=files, data=form)
    assert result.status_code == status, result.text
    return result.json() if result.status_code == 200 else result


def _offline_manifest_url(model):
    model_id = model["download_url"].split("/")[-2]
    return f"/api/asset-models/{model_id}/offline-package/manifest"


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


def test_gltf_detail_offers_dependency_upload_and_offline_manifest(client):
    source = (Path(__file__).resolve().parents[2] / "examples" / "asset_download" / "sample-triangle.gltf").read_bytes()
    model = _upload(client, "sample.gltf", source)

    page = client.get(f"/assets/{ASSET}").text

    assert model["format"] == "GLTF"
    assert 'data-format="gltf"' in page
    assert 'id="asset-package-manifest-button"' in page
    assert 'id="asset-model-dependencies" type="file" webkitdirectory' in page
    assert 'dependencyFile.webkitRelativePath' in page
    assert 'pathSegments.slice(1).join("/")' in page
    assert 'dependencyPath === mainFile.name' in page
    assert 'uploadData.append("dependencies", dependencyFile, dependencyFile.name)' in page
    assert 'uploadData.append("dependency_paths", JSON.stringify(dependencyPaths))' in page
    assert 'dependencyDirectoryInput.value = ""' in page
    assert 'addList("缺失依赖（离线包不完整）"' in page
    assert 'addList("无法打包的依赖"' in page
    assert 'return `URI：${typeof uri === "string" ? uri : "未知"} · 原因：${reason}`;' in page
    assert 'remote_uri: "不支持远程 URI"' in page
    assert 'unsafe_path: "路径不安全"' in page
    assert "下载完整离线 ZIP" in page


def test_gltf_offline_package_lists_and_archives_only_referenced_dependencies(client):
    sample_dir = Path(__file__).resolve().parents[2] / "examples" / "asset_download" / "gltf-offline-sample"
    source = (sample_dir / "sample-textured-triangle.gltf").read_bytes()
    buffer_data = (sample_dir / "geometry" / "sample-textured-triangle.bin").read_bytes()
    texture_data = (sample_dir / "textures" / "sample-texture.png").read_bytes()
    unused_data = b"not referenced by the glTF"
    model = _upload_gltf(
        client,
        source,
        [
            ("geometry/sample-textured-triangle.bin", buffer_data),
            ("textures/sample-texture.png", texture_data),
            ("unused.txt", unused_data),
        ],
        filename="sample-textured-triangle.gltf",
    )

    manifest = client.get(_offline_manifest_url(model)).json()
    assert manifest["complete"] is True
    assert manifest["missing_dependencies"] == []
    assert manifest["unsupported_dependencies"] == []
    assert {entry["path"] for entry in manifest["files"]} == {
        "sample-textured-triangle.gltf",
        "geometry/sample-textured-triangle.bin",
        "textures/sample-texture.png",
    }

    response = client.get(manifest["download_url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as package:
        assert set(package.namelist()) == {
            "sample-textured-triangle.gltf",
            "geometry/sample-textured-triangle.bin",
            "textures/sample-texture.png",
        }
        assert package.read("sample-textured-triangle.gltf") == source
        assert package.read("geometry/sample-textured-triangle.bin") == buffer_data
        assert package.read("textures/sample-texture.png") == texture_data
        assert "unused.txt" not in package.namelist()

    assert client.get(model["download_url"]).content == source


def test_gltf_missing_texture_makes_manifest_incomplete_and_blocks_download(client):
    source = json.dumps(
        {
            "buffers": [{"uri": "mesh.bin"}],
            "images": [{"uri": "textures/missing.png"}],
        }
    ).encode()
    model = _upload_gltf(client, source, [("mesh.bin", b"mesh")])

    manifest = client.get(_offline_manifest_url(model)).json()
    assert manifest["complete"] is False
    assert manifest["missing_dependencies"] == ["textures/missing.png"]
    assert manifest["unsupported_dependencies"] == []
    assert {entry["path"] for entry in manifest["files"]} == {"offline.gltf", "mesh.bin"}

    response = client.get(manifest["download_url"])
    assert response.status_code == 409
    assert response.json()["detail"]["manifest"] == manifest


@pytest.mark.parametrize(
    ("uri", "reason"),
    [
        ("https://example.invalid/mesh.bin", "remote_uri"),
        ("../mesh.bin", "unsafe_path"),
        ("textures/%2fescape.bin", "unsafe_path"),
        ("mesh.bin?version=2", "query_or_fragment"),
    ],
)
def test_gltf_unknown_or_unsafe_uri_is_reported_as_unsupported(client, uri, reason):
    source = json.dumps({"buffers": [{"uri": uri}]}).encode()
    model = _upload_gltf(client, source)

    manifest = client.get(_offline_manifest_url(model)).json()
    assert manifest["complete"] is False
    assert manifest["missing_dependencies"] == []
    assert manifest["unsupported_dependencies"] == [{"uri": uri, "reason": reason}]
    assert client.get(manifest["download_url"]).status_code == 409


@pytest.mark.parametrize(
    "path",
    ["../escape.bin", "/absolute.bin", r"folder\\escape.bin", "folder//empty.bin", "C:/drive.bin"],
)
def test_gltf_upload_rejects_noncanonical_dependency_paths(client, path):
    source = json.dumps({"buffers": [{"uri": "mesh.bin"}]}).encode()

    response = _upload_gltf(
        client,
        source,
        [("mesh.bin", b"mesh")],
        dependency_paths=[path],
        status=422,
    )
    assert "规范 POSIX 相对路径" in response.text


def test_replacing_model_cascades_old_dependency_rows(client):
    source = json.dumps({"buffers": [{"uri": "mesh.bin"}]}).encode()
    first = _upload_gltf(client, source, [("mesh.bin", b"old mesh")])
    assert client.get(_offline_manifest_url(first)).json()["complete"] is True
    old_model_id = int(first["download_url"].split("/")[-2])
    with sqlite3.connect(client.app.state.db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM asset_model_dependencies WHERE model_id = ?",
            (old_model_id,),
        ).fetchone()[0] == 1

    replacement = _upload_gltf(client, source)
    manifest = client.get(_offline_manifest_url(replacement)).json()
    assert manifest["complete"] is False
    assert manifest["missing_dependencies"] == ["mesh.bin"]
    assert client.get(replacement["download_url"]).content == source
    with sqlite3.connect(client.app.state.db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM asset_model_dependencies WHERE model_id = ?",
            (old_model_id,),
        ).fetchone()[0] == 0


def test_glb_offline_download_preserves_original_bytes(client):
    source = b"glTF\x02\x00\x00\x00binary-original-bytes"
    model = _upload(client, "sample.glb", source)

    manifest = client.get(_offline_manifest_url(model)).json()
    response = client.get(manifest["download_url"])
    assert manifest["complete"] is True
    assert manifest["files"] == [{"path": "sample.glb", "size": len(source)}]
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.content == source


def test_legacy_asset_model_rows_migrate_model_path_from_filename(tmp_path):
    db_path = tmp_path / "legacy-model.db"
    app = create_app(db_path=db_path, seed=True)
    with TestClient(app):
        pass

    conn = create_connection(db_path)
    try:
        conn.execute(
            "INSERT INTO asset_models (asset_id, filename, model_path, original) VALUES (?, ?, ?, ?)",
            (ASSET, "legacy.gltf", "legacy.gltf", b"{}"),
        )
        conn.execute("ALTER TABLE asset_models DROP COLUMN model_path")
        conn.commit()

        init_schema(conn)

        row = conn.execute(
            "SELECT filename, model_path FROM asset_models WHERE asset_id = ?", (ASSET,)
        ).fetchone()
        assert row["filename"] == "legacy.gltf"
        assert row["model_path"] == "legacy.gltf"
    finally:
        conn.close()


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
