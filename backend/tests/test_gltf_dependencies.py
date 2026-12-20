"""Read-only glTF dependency checks through the authenticated model API."""

import hashlib
import json
import socket
from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

import pytest
from app.database import db_session
from app.main import create_app
from fastapi.testclient import TestClient

from spatial_asset_hub.asset_models import api as asset_model_api

ASSET_ID = "EQ-STK-101-003"
PRIVATE_CONTENT = "private-model-content-must-not-be-echoed"


def _upload_model(client, document, filename="assembly.gltf"):
    source = (
        document
        if isinstance(document, bytes)
        else json.dumps(document, ensure_ascii=False).encode("utf-8")
    )
    response = client.put(
        f"/api/assets/{ASSET_ID}/model", files={"file": (filename, source)}
    )
    assert response.status_code == 200, response.text
    model_id = int(response.json()["download_url"].split("/")[-2])
    return model_id, source


def _dependencies(client, model_id):
    response = client.get(f"/api/asset-models/{model_id}/dependencies")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    return response.json()


def _model_hash(client, model_id):
    with db_session(client.app.state.db_path) as connection:
        row = connection.execute(
            "SELECT original FROM asset_models WHERE id = ?", (model_id,)
        ).fetchone()
    assert row is not None
    return hashlib.sha256(row["original"]).hexdigest()


@pytest.mark.parametrize("configured_root", [False, True], ids=["default", "env"])
def test_dependencies_follow_filesystem_repairs_without_changing_original(
    tmp_path, authenticated_client_factory, monkeypatch, configured_root
):
    if configured_root:
        files_root = tmp_path / "external-model-files"
        monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    else:
        files_root = tmp_path / "model-files"
        monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    filename = "装配模型.GLTF"
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"uri": "geometry.bin", "byteLength": 4}],
        "images": [{"uri": "textures/albedo.png"}],
    }
    with authenticated_client_factory(create_app(tmp_path / "models.db")) as client:
        model_id, source = _upload_model(client, document, filename)
        original_hash = hashlib.sha256(source).hexdigest()
        model_directory = files_root / str(model_id)
        texture = model_directory / "textures" / "albedo.png"
        texture.parent.mkdir(parents=True)
        texture.write_bytes(b"only existence is checked, not image decoding")
        (model_directory / "geometry.bin").write_bytes(b"mesh")
        expected_dependencies = [
            {"kind": "buffer", "index": 0, "path": "geometry.bin", "status": "present"},
            {
                "kind": "image",
                "index": 0,
                "path": "textures/albedo.png",
                "status": "present",
            },
        ]

        complete = _dependencies(client, model_id)
        assert complete["model_id"] == model_id
        assert complete["filename"] == filename
        assert complete["dependencies"] == expected_dependencies
        assert complete["missing_files"] == []
        assert "缺" in complete["missing_text"]
        assert _model_hash(client, model_id) == original_hash

        texture.unlink()
        missing = _dependencies(client, model_id)
        assert missing["dependencies"] == [
            expected_dependencies[0],
            {**expected_dependencies[1], "status": "missing"},
        ]
        assert missing["missing_files"] == ["textures/albedo.png"]
        assert "缺" in missing["missing_text"]
        assert missing["missing_text"].count("textures/albedo.png") == 1
        assert _model_hash(client, model_id) == original_hash

        texture.write_bytes(b"restored texture")
        assert _dependencies(client, model_id) == complete
        assert _model_hash(client, model_id) == original_hash
        assert client.get(f"/api/asset-models/{model_id}/download").content == source
        assert texture.read_bytes() == b"restored texture"
        assert (model_directory / "geometry.bin").read_bytes() == b"mesh"
        assert str(tmp_path) not in json.dumps(missing, ensure_ascii=False)


def test_embedded_remote_and_encoded_references_keep_order_and_deduplicate_missing(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    document = {
        "asset": {"version": "2.0"},
        "buffers": [
            {"uri": "./missing%20data.bin", "byteLength": 4},
            {"uri": "missing data.bin", "byteLength": 4},
            {"uri": "data:application/octet-stream;base64,bWVzaA==", "byteLength": 4},
            {"uri": "https://example.invalid/mesh.bin", "byteLength": 4},
        ],
        "bufferViews": [{"buffer": 2, "byteOffset": 0, "byteLength": 4}],
        "images": [
            {"uri": "textures/%E8%B4%B4%E5%9B%BE%20one.png"},
            {"uri": "missing%20data.bin"},
            {"uri": "data:image/png;base64,cGl4ZWw="},
            {"bufferView": 0, "mimeType": "image/png"},
            {"uri": "http://127.0.0.1:9/pixel.png"},
            {"uri": "textures/normal.png"},
        ],
    }
    model_id, source = _upload_model(client, document)
    texture = tmp_path / "model-files" / str(model_id) / "textures" / "贴图 one.png"
    texture.parent.mkdir(parents=True)
    texture.write_bytes(b"local texture")

    def reject_network(*arguments, **keywords):
        pytest.fail("Dependency inspection must not resolve or contact remote hosts")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    result = _dependencies(client, model_id)

    assert [
        (dependency["kind"], dependency["index"], dependency["status"])
        for dependency in result["dependencies"]
    ] == [
        ("buffer", 0, "missing"),
        ("buffer", 1, "missing"),
        ("buffer", 2, "embedded"),
        ("buffer", 3, "remote"),
        ("image", 0, "present"),
        ("image", 1, "missing"),
        ("image", 2, "embedded"),
        ("image", 3, "embedded"),
        ("image", 4, "remote"),
        ("image", 5, "missing"),
    ]
    dependencies = result["dependencies"]
    assert dependencies[0]["path"] == dependencies[1]["path"] == "missing data.bin"
    assert dependencies[3]["path"] == "https://example.invalid/mesh.bin"
    assert dependencies[4]["path"] == "textures/贴图 one.png"
    assert dependencies[8]["path"] == "http://127.0.0.1:9/pixel.png"
    assert result["missing_files"] == ["missing data.bin", "textures/normal.png"]
    assert "缺" in result["missing_text"]
    for relative_path in result["missing_files"]:
        assert result["missing_text"].count(relative_path) == 1
    assert result["missing_text"].index("missing data.bin") < result["missing_text"].index(
        "textures/normal.png"
    )
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_unsafe_paths_are_blocked_without_disclosing_server_paths(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    files_root = tmp_path / "model-files"
    files_root.mkdir()
    outside_file = files_root / "private.bin"
    outside_file.write_text(PRIVATE_CONTENT, encoding="utf-8")
    unsafe_uris = [
        "../private.bin",
        "%2e%2e/private.bin",
        "..%2fprivate.bin",
        str(outside_file),
        str(outside_file).replace("/", "%2F"),
        "C:\\server\\private.bin",
        "C:/server/private.bin",
        "%43%3a%2fserver%2fprivate.bin",
        f"file://{outside_file}",
        "ftp://example.invalid/private.bin",
        "javascript:private.bin",
        "\\\\server\\share\\private.bin",
        "invalid%ZZ.bin",
        "%00private.bin",
    ]
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": uri} for uri in unsafe_uris]}
    )
    (files_root / str(model_id)).mkdir()

    result = _dependencies(client, model_id)

    assert len(result["dependencies"]) == len(unsafe_uris)
    assert [dependency["index"] for dependency in result["dependencies"]] == list(
        range(len(unsafe_uris))
    )
    assert all(
        dependency["kind"] == "buffer" and dependency["status"] == "blocked"
        for dependency in result["dependencies"]
    )
    assert result["missing_files"] == []
    serialized = json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in serialized
    assert PRIVATE_CONTENT not in serialized
    assert outside_file.read_text(encoding="utf-8") == PRIVATE_CONTENT
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.invalid/bad\ud800.bin",
        "http://example.invalid/mesh.bin?name=\udfff",
        "//example.invalid/bad\ud800.png",
    ],
    ids=["https-path", "http-query", "scheme-relative"],
)
def test_remote_uris_with_invalid_unicode_are_blocked(client, uri):
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"uri": uri}],
        "images": [{"uri": uri}],
    }
    model_id, source = _upload_model(client, json.dumps(document).encode("utf-8"))

    result = _dependencies(client, model_id)

    assert result["dependencies"] == [
        {
            "kind": kind,
            "index": 0,
            "path": "（不安全路径已隐藏）",
            "status": "blocked",
        }
        for kind in ("buffer", "image")
    ]
    assert result["missing_files"] == []
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()
    assert client.get(f"/api/asset-models/{model_id}/download").content == source


@pytest.mark.parametrize("symlink_kind", ["file", "directory", "model-directory"])
def test_symlinks_cannot_escape_the_model_directory(
    client, tmp_path, monkeypatch, symlink_kind
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    outside_directory = tmp_path / "server-private"
    outside_directory.mkdir()
    outside_file = outside_directory / "private.bin"
    outside_file.write_text(PRIVATE_CONTENT, encoding="utf-8")
    relative_path = {
        "file": "linked.bin",
        "directory": "linked/private.bin",
        "model-directory": "private.bin",
    }[symlink_kind]
    model_id, source = _upload_model(
        client,
        {"asset": {"version": "2.0"}, "buffers": [{"uri": relative_path}]},
    )
    model_directory = tmp_path / "model-files" / str(model_id)
    model_directory.parent.mkdir()
    if symlink_kind == "model-directory":
        model_directory.symlink_to(outside_directory, target_is_directory=True)
    else:
        model_directory.mkdir()
        if symlink_kind == "file":
            (model_directory / "linked.bin").symlink_to(outside_file)
        else:
            (model_directory / "linked").symlink_to(
                outside_directory, target_is_directory=True
            )

    result = _dependencies(client, model_id)

    assert len(result["dependencies"]) == 1
    assert result["dependencies"][0]["status"] == "blocked"
    assert result["missing_files"] == []
    serialized = json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in serialized
    assert PRIVATE_CONTENT not in serialized
    assert outside_file.read_text(encoding="utf-8") == PRIVATE_CONTENT
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize(
    ("symlink_state", "expected_status"),
    [("internal", "present"), ("dangling", "missing"), ("loop", "blocked")],
)
def test_symlinks_within_the_model_directory_report_target_state(
    client, tmp_path, monkeypatch, symlink_state, expected_status
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    model_id, source = _upload_model(
        client,
        {"asset": {"version": "2.0"}, "buffers": [{"uri": "linked.bin"}]},
    )
    model_directory = tmp_path / "model-files" / str(model_id)
    model_directory.mkdir(parents=True)
    linked_file = model_directory / "linked.bin"
    target = linked_file if symlink_state == "loop" else model_directory / "target.bin"
    if symlink_state == "internal":
        target.write_bytes(b"mesh")
    linked_file.symlink_to(target)

    result = _dependencies(client, model_id)

    expected_path = "（不安全路径已隐藏）" if expected_status == "blocked" else "linked.bin"
    assert result["dependencies"] == [
        {"kind": "buffer", "index": 0, "path": expected_path, "status": expected_status}
    ]
    assert result["missing_files"] == (["linked.bin"] if expected_status == "missing" else [])
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()
    if symlink_state == "internal":
        assert target.read_bytes() == b"mesh"


def test_dependency_checks_require_login_and_allow_reader_roles(
    tmp_path, authenticated_client_factory
):
    app = create_app(tmp_path / "access.db")
    with authenticated_client_factory(app) as admin:
        model_id, source = _upload_model(
            admin,
            {"asset": {"version": "2.0"}, "buffers": [{"uri": "missing.bin"}]},
        )
        expected = _dependencies(admin, model_id)
        assert admin.get("/api/asset-models/999999999/dependencies").status_code == 404

    endpoint = f"/api/asset-models/{model_id}/dependencies"
    with TestClient(app) as anonymous:
        assert anonymous.get(endpoint).status_code == 401
        assert anonymous.get("/api/asset-models/999999999/dependencies").status_code == 401

    for role in ("requester", "auditor"):
        with authenticated_client_factory(
            app, f"{role}.test", f"synthetic-{role}-pass"
        ) as reader:
            assert _dependencies(reader, model_id) == expected
            assert _model_hash(reader, model_id) == hashlib.sha256(source).hexdigest()


def test_offline_package_preserves_gltf_relative_paths_and_only_includes_references(
    client, tmp_path, monkeypatch
):
    files_root = tmp_path / "external-model-files"
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    document = {
        "asset": {"version": "2.0"},
        "buffers": [
            {"uri": "./geometry/mesh%20data.bin", "byteLength": 4},
            {"uri": "geometry/unused/../mesh data.bin", "byteLength": 4},
            {"uri": "data:application/octet-stream;base64,bWVzaA==", "byteLength": 4},
        ],
        "images": [{"uri": "textures/%E8%B4%B4%E5%9B%BE%20one.png"}],
    }
    filename = "装配模型.GLTF"
    model_id, source = _upload_model(client, document, filename)
    model_directory = files_root / str(model_id)
    (model_directory / "geometry").mkdir(parents=True)
    (model_directory / "textures").mkdir()
    (model_directory / "geometry" / "mesh data.bin").write_bytes(b"mesh")
    (model_directory / "textures" / "贴图 one.png").write_bytes(b"texture")
    (model_directory / "not-referenced.bin").write_bytes(b"ignore")
    other_model_directory = files_root / str(model_id + 1000)
    other_model_directory.mkdir()
    (other_model_directory / "private.bin").write_bytes(b"other model")

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == (
        f"attachment; filename*=UTF-8''model-{model_id}-offline-package.zip"
    )
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == [
            filename,
            "geometry/mesh data.bin",
            "textures/贴图 one.png",
        ]
        assert archive.read(filename) == source
        assert archive.read("geometry/mesh data.bin") == b"mesh"
        assert archive.read("textures/贴图 one.png") == b"texture"
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_offline_package_embedded_resources_need_no_dependency_directory(client):
    model_id, source = _upload_model(
        client,
        {
            "asset": {"version": "2.0"},
            "buffers": [
                {"uri": "data:application/octet-stream;base64,bWVzaA=="},
            ],
            "images": [{"bufferView": 0, "mimeType": "image/png"}],
        },
    )

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        assert archive.namelist() == ["assembly.gltf"]
        assert archive.read("assembly.gltf") == source


@pytest.mark.parametrize(
    ("uri", "status"),
    [
        ("missing.bin", "missing"),
        ("https://example.invalid/mesh.bin", "remote"),
        ("//example.invalid/mesh.bin", "remote"),
        ("%2e%2e/private.bin", "blocked"),
    ],
)
def test_offline_package_rejects_each_unavailable_dependency(client, uri, status):
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": uri}]}
    )

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["missing_files"] == ([uri] if status == "missing" else [])
    assert [item["status"] for item in detail["unpackaged_files"]] == (
        [] if status == "missing" else [status]
    )
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize("changed_state", ["missing", "outside", "loop"])
def test_offline_package_rechecks_local_files_after_inspection(
    client, tmp_path, monkeypatch, changed_state
):
    files_root = tmp_path / "model-files"
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]}
    )
    dependency = files_root / str(model_id) / "mesh.bin"
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh")
    outside = tmp_path / "private.bin"
    outside.write_text(PRIVATE_CONTENT, encoding="utf-8")
    original_inspector = asset_model_api.inspect_gltf_dependencies

    def inspect_then_change(*arguments):
        result = original_inspector(*arguments)
        assert result["dependencies"][0]["status"] == "present"
        dependency.unlink()
        if changed_state != "missing":
            dependency.symlink_to(outside if changed_state == "outside" else dependency)
        return result

    monkeypatch.setattr(asset_model_api, "inspect_gltf_dependencies", inspect_then_change)

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["missing_files"] == (["mesh.bin"] if changed_state == "missing" else [])
    assert [item["status"] for item in detail["unpackaged_files"]] == (
        [] if changed_state == "missing" else ["blocked"]
    )
    assert str(tmp_path) not in response.text
    assert PRIVATE_CONTENT not in response.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize("replaced_component", ["mesh.bin", "geometry"])
def test_offline_package_rejects_symlink_swaps_during_file_open(
    client, tmp_path, monkeypatch, replaced_component
):
    files_root = tmp_path / "model-files"
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    model_id, source = _upload_model(
        client,
        {"asset": {"version": "2.0"}, "buffers": [{"uri": "geometry/mesh.bin"}]},
    )
    model_directory = files_root / str(model_id)
    dependency = model_directory / "geometry" / "mesh.bin"
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh")
    outside_directory = tmp_path / "private-directory"
    outside_directory.mkdir()
    outside_file = outside_directory / "mesh.bin"
    outside_file.write_text(PRIVATE_CONTENT, encoding="utf-8")
    original_open = asset_model_api.os.open
    replaced = False

    def open_then_replace(path, flags, *arguments, **keywords):
        nonlocal replaced
        if not replaced and path == replaced_component and "dir_fd" in keywords:
            replaced = True
            dependency.unlink()
            target = dependency if replaced_component == "mesh.bin" else dependency.parent
            if target == dependency.parent:
                target.rmdir()
            target.symlink_to(
                outside_file if target == dependency else outside_directory,
                target_is_directory=target != dependency,
            )
        return original_open(path, flags, *arguments, **keywords)

    monkeypatch.setattr(asset_model_api.os, "open", open_then_replace)

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert replaced
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["missing_files"] == []
    assert [item["status"] for item in detail["unpackaged_files"]] == ["blocked"]
    assert PRIVATE_CONTENT not in response.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize("relative_path", ["assembly.gltf", "assembly.gltf/mesh.bin"])
def test_offline_package_rejects_main_filename_collisions(
    client, tmp_path, monkeypatch, relative_path
):
    files_root = tmp_path / "model-files"
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": relative_path}]}
    )
    dependency = files_root / str(model_id) / relative_path
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh")

    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["missing_files"] == []
    assert response.json()["detail"]["unpackaged_files"][0]["status"] == "blocked"
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_offline_package_blocks_missing_remote_and_unsafe_references(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    files_root = tmp_path / "model-files"
    model_id, source = _upload_model(
        client,
        {
            "asset": {"version": "2.0"},
            "buffers": [
                {"uri": "missing.bin"},
                {"uri": "https://example.invalid/mesh.bin"},
                {"uri": "../private.bin"},
                {"uri": "linked.bin"},
            ],
        },
    )
    outside_file = tmp_path / "private.bin"
    outside_file.write_text(PRIVATE_CONTENT, encoding="utf-8")
    model_directory = files_root / str(model_id)
    model_directory.mkdir(parents=True)
    (model_directory / "linked.bin").symlink_to(outside_file)

    def reject_network(*arguments, **keywords):
        pytest.fail("Offline packaging must not resolve or contact remote hosts")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    response = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["message"]
    assert detail["missing_files"] == ["missing.bin"]
    assert [item["status"] for item in detail["unpackaged_files"]] == [
        "remote",
        "blocked",
        "blocked",
    ]
    assert detail["unpackaged_files"][0]["path"] == "https://example.invalid/mesh.bin"
    assert all(item["reason"] for item in detail["unpackaged_files"])
    assert "（不安全路径已隐藏）" in json.dumps(detail, ensure_ascii=False)
    assert str(tmp_path) not in response.text
    assert PRIVATE_CONTENT not in response.text
    assert outside_file.read_text(encoding="utf-8") == PRIVATE_CONTENT
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_offline_package_requires_login_and_allows_reader_roles(
    tmp_path, authenticated_client_factory
):
    app = create_app(tmp_path / "offline-package-access.db")
    with authenticated_client_factory(app) as admin:
        model_id, source = _upload_model(
            admin,
            {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]},
        )
        model_directory = tmp_path / "model-files" / str(model_id)
        model_directory.mkdir(parents=True)
        (model_directory / "mesh.bin").write_bytes(b"mesh")
        assert admin.get(
            f"/api/asset-models/{model_id}/offline-package"
        ).status_code == 200
        assert admin.get("/api/asset-models/999999999/offline-package").status_code == 404

    endpoint = f"/api/asset-models/{model_id}/offline-package"
    with TestClient(app) as anonymous:
        assert anonymous.get(endpoint).status_code == 401
        assert anonymous.get("/api/asset-models/999999999/offline-package").status_code == 401

    for role in ("requester", "auditor"):
        with authenticated_client_factory(
            app, f"{role}.test", f"synthetic-{role}-pass"
        ) as reader:
            response = reader.get(endpoint)
            assert response.status_code == 200
            with ZipFile(BytesIO(response.content)) as archive:
                assert archive.read("assembly.gltf") == source


@pytest.mark.parametrize("endpoint", ["dependencies", "offline-package"])
@pytest.mark.parametrize(
    ("document", "filename"),
    [
        (b'{"buffers": [', "invalid.gltf"),
        (b"\xff", "invalid.gltf"),
        ([], "invalid.gltf"),
        ({"buffers": {}}, "invalid.gltf"),
        ({"images": {}}, "invalid.gltf"),
        ({"buffers": [[]]}, "invalid.gltf"),
        ({"images": [PRIVATE_CONTENT]}, "invalid.gltf"),
        ({"buffers": [{"uri": 42}]}, "invalid.gltf"),
        ({"images": [{"uri": [PRIVATE_CONTENT]}]}, "invalid.gltf"),
        ({"buffers": [{}]}, "invalid.gltf"),
        ({"images": [{"bufferView": True}]}, "invalid.gltf"),
        ({"asset": {"version": "2.0"}}, "assembly.glb"),
    ],
    ids=[
        "invalid-json",
        "invalid-utf8",
        "top-level-array",
        "buffers-not-array",
        "images-not-array",
        "buffer-not-object",
        "image-not-object",
        "buffer-uri-not-string",
        "image-uri-not-string",
        "missing-uri",
        "invalid-buffer-view",
        "unsupported-format",
    ],
)
def test_invalid_gltf_returns_safe_422_without_modifying_upload(
    client, tmp_path, document, filename, endpoint
):
    if isinstance(document, dict):
        document = {
            "private_path": str(tmp_path / PRIVATE_CONTENT),
            **document,
        }
    model_id, source = _upload_model(client, document, filename)

    response = client.get(f"/api/asset-models/{model_id}/{endpoint}")

    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]
    assert str(tmp_path) not in response.text
    assert PRIVATE_CONTENT not in response.text
    assert "Traceback" not in response.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()
    assert client.get(f"/api/asset-models/{model_id}/download").content == source


@pytest.mark.parametrize("configured_root", [False, True], ids=["default", "env"])
def test_gltf_preview_serves_original_scene_and_only_declared_local_resources(
    client, tmp_path, monkeypatch, configured_root
):
    files_root = tmp_path / ("external-model-files" if configured_root else "model-files")
    if configured_root:
        monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    else:
        monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    filename = "装配模型.GLTF"
    model_id, source = _upload_model(
        client,
        {
            "asset": {"version": "2.0"},
            "buffers": [
                {"uri": "./geometry/mesh%20data.bin", "byteLength": 4},
                {"uri": "data:application/octet-stream;base64,bWVzaA==", "byteLength": 4},
            ],
            "images": [{"uri": "textures/%E8%B4%B4%E5%9B%BE%20one.png"}],
        },
        filename,
    )
    model_directory = files_root / str(model_id)
    (model_directory / "geometry").mkdir(parents=True)
    (model_directory / "textures").mkdir()
    (model_directory / "geometry" / "mesh data.bin").write_bytes(b"mesh")
    (model_directory / "textures" / "贴图 one.png").write_bytes(b"texture")
    (model_directory / "private.bin").write_text(PRIVATE_CONTENT, encoding="utf-8")
    base = f"/api/asset-models/{model_id}/gltf"

    for path, expected, media_type in [
        (filename, source, "model/gltf+json"),
        ("geometry/mesh data.bin", b"mesh", "application/octet-stream"),
        ("textures/贴图 one.png", b"texture", "image/png"),
    ]:
        response = client.get(f"{base}/{quote(path, safe='/')}")
        assert response.status_code == 200, response.text
        assert response.content == expected
        assert response.headers["content-type"] == media_type
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"

    undeclared = client.get(f"{base}/private.bin")
    assert undeclared.status_code == 404
    assert PRIVATE_CONTENT not in undeclared.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_gltf_preview_embedded_resources_need_no_dependency_directory(client):
    model_id, source = _upload_model(
        client,
        {
            "asset": {"version": "2.0"},
            "buffers": [{"uri": "data:application/octet-stream;base64,bWVzaA=="}],
            "images": [{"bufferView": 0, "mimeType": "image/png"}],
        },
    )

    response = client.get(f"/api/asset-models/{model_id}/gltf/assembly.gltf")

    assert response.status_code == 200, response.text
    assert response.content == source


def test_gltf_preview_blocks_scene_until_missing_dependency_is_repaired(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]}
    )
    base = f"/api/asset-models/{model_id}/gltf"

    response = client.get(f"{base}/assembly.gltf")
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["missing_files"] == ["mesh.bin"]
    assert client.get(f"{base}/mesh.bin").status_code == 404

    dependency = tmp_path / "model-files" / str(model_id) / "mesh.bin"
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh")
    assert client.get(f"{base}/assembly.gltf").content == source
    assert client.get(f"{base}/mesh.bin").content == b"mesh"

    dependency.unlink()
    assert client.get(f"{base}/assembly.gltf").status_code == 409
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.invalid/mesh.bin",
        "//example.invalid/mesh.bin",
        "../private.bin",
        "%2e%2e/private.bin",
        "file:///server/private.bin",
    ],
    ids=["https", "scheme-relative", "traversal", "encoded-traversal", "file-uri"],
)
def test_gltf_preview_blocks_remote_and_unsafe_references_without_network(
    client, tmp_path, monkeypatch, uri
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": uri}]}
    )
    files_root = tmp_path / "model-files"
    files_root.mkdir()
    (files_root / "private.bin").write_text(PRIVATE_CONTENT, encoding="utf-8")

    def reject_network(*arguments, **keywords):
        pytest.fail("glTF preview must not resolve or contact remote hosts")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    base = f"/api/asset-models/{model_id}/gltf"
    scene = client.get(f"{base}/assembly.gltf")
    resource = client.get(f"{base}/{quote(uri, safe='')}")

    assert scene.status_code == 409, scene.text
    assert resource.status_code == 404, resource.text
    for response in (scene, resource):
        assert str(tmp_path) not in response.text
        assert PRIVATE_CONTENT not in response.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_gltf_preview_rejects_oversized_scene_dependency_and_direct_resource(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    monkeypatch.setattr(asset_model_api, "MAX_GLTF_PREVIEW_RESOURCE_BYTES", 4)
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]}
    )
    dependency = tmp_path / "model-files" / str(model_id) / "mesh.bin"
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh!")
    base = f"/api/asset-models/{model_id}/gltf"

    assert client.get(f"{base}/assembly.gltf").status_code == 409
    assert client.get(f"{base}/mesh.bin").status_code == 409

    dependency.write_bytes(b"mesh")
    assert client.get(f"{base}/assembly.gltf").content == source
    assert client.get(f"{base}/mesh.bin").content == b"mesh"
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_gltf_preview_total_size_counts_unique_dependencies_and_rejects_excess(
    client, tmp_path, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    monkeypatch.setattr(asset_model_api, "MAX_GLTF_PREVIEW_RESOURCE_BYTES", 8)
    monkeypatch.setattr(asset_model_api, "MAX_GLTF_PREVIEW_TOTAL_BYTES", 8)
    model_id, source = _upload_model(
        client,
        {
            "asset": {"version": "2.0"},
            "buffers": [{"uri": "mesh.bin"}, {"uri": "./mesh.bin"}],
            "images": [{"uri": "pixel.png"}],
        },
    )
    model_directory = tmp_path / "model-files" / str(model_id)
    model_directory.mkdir(parents=True)
    (model_directory / "mesh.bin").write_bytes(b"mesh")
    texture = model_directory / "pixel.png"
    texture.write_bytes(b"rgba")
    base = f"/api/asset-models/{model_id}/gltf"
    assert client.get(f"{base}/assembly.gltf").content == source

    texture.write_bytes(b"rgba!")
    assert client.get(f"{base}/assembly.gltf").status_code == 409
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize("symlink_kind", ["file", "directory", "model-directory"])
def test_gltf_preview_rejects_symlink_dependencies_outside_model_directory(
    client, tmp_path, monkeypatch, symlink_kind
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    outside_directory = tmp_path / "server-private"
    outside_directory.mkdir()
    outside_file = outside_directory / "private.bin"
    outside_file.write_text(PRIVATE_CONTENT, encoding="utf-8")
    relative_path = {
        "file": "linked.bin",
        "directory": "linked/private.bin",
        "model-directory": "private.bin",
    }[symlink_kind]
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": relative_path}]}
    )
    model_directory = tmp_path / "model-files" / str(model_id)
    model_directory.parent.mkdir()
    if symlink_kind == "model-directory":
        model_directory.symlink_to(outside_directory, target_is_directory=True)
    else:
        model_directory.mkdir()
        if symlink_kind == "file":
            (model_directory / "linked.bin").symlink_to(outside_file)
        else:
            (model_directory / "linked").symlink_to(outside_directory, target_is_directory=True)
    base = f"/api/asset-models/{model_id}/gltf"

    for path, expected_status in [("assembly.gltf", 409), (relative_path, 404)]:
        response = client.get(f"{base}/{path}")
        assert response.status_code == expected_status, response.text
        assert str(tmp_path) not in response.text
        assert PRIVATE_CONTENT not in response.text
    assert outside_file.read_text(encoding="utf-8") == PRIVATE_CONTENT
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


@pytest.mark.parametrize("path", ["assembly.gltf", "mesh.bin"], ids=["scene", "resource"])
def test_gltf_preview_rechecks_symlink_swaps_after_dependency_inspection(
    client, tmp_path, monkeypatch, path
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    model_id, source = _upload_model(
        client, {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]}
    )
    dependency = tmp_path / "model-files" / str(model_id) / "mesh.bin"
    dependency.parent.mkdir(parents=True)
    dependency.write_bytes(b"mesh")
    outside = tmp_path / "private.bin"
    outside.write_text(PRIVATE_CONTENT, encoding="utf-8")
    original_inspector = asset_model_api.inspect_gltf_dependencies

    def inspect_then_replace(*arguments):
        result = original_inspector(*arguments)
        assert result["dependencies"][0]["status"] == "present"
        dependency.unlink()
        dependency.symlink_to(outside)
        return result

    monkeypatch.setattr(asset_model_api, "inspect_gltf_dependencies", inspect_then_replace)
    response = client.get(f"/api/asset-models/{model_id}/gltf/{path}")

    assert response.status_code == 409, response.text
    assert str(tmp_path) not in response.text
    assert PRIVATE_CONTENT not in response.text
    assert _model_hash(client, model_id) == hashlib.sha256(source).hexdigest()


def test_gltf_preview_requires_login_and_allows_reader_roles(
    tmp_path, authenticated_client_factory, monkeypatch
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    app = create_app(tmp_path / "gltf-preview-access.db")
    with authenticated_client_factory(app) as admin:
        model_id, source = _upload_model(
            admin, {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin"}]}
        )
        dependency = tmp_path / "model-files" / str(model_id) / "mesh.bin"
        dependency.parent.mkdir(parents=True)
        dependency.write_bytes(b"mesh")

    base = f"/api/asset-models/{model_id}/gltf"
    with TestClient(app) as anonymous:
        assert anonymous.get(f"{base}/assembly.gltf").status_code == 401
        assert anonymous.get(f"{base}/mesh.bin").status_code == 401
        assert anonymous.get("/api/asset-models/999999999/gltf/assembly.gltf").status_code == 401

    for role in ("requester", "auditor"):
        with authenticated_client_factory(
            app, f"{role}.test", f"synthetic-{role}-pass"
        ) as reader:
            assert reader.get(f"{base}/assembly.gltf").content == source
            assert reader.get(f"{base}/mesh.bin").content == b"mesh"
            assert reader.get("/api/asset-models/999999999/gltf/assembly.gltf").status_code == 404
