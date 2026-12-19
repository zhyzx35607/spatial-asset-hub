"""Path-first glTF inspection works without uploading or changing model files."""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from spatial_asset_hub.asset_models.gltf_dependencies import (
    inspect_local_gltf_dependencies,
)

DEPENDENCIES_SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "spatial_asset_hub"
    / "asset_models"
    / "gltf_dependencies.py"
)


def _write_model(directory, document, filename="装配 模型.GLTF"):
    directory.mkdir(parents=True)
    model = directory / filename
    model.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return model


def _run_cli(directory, *arguments):
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(DEPENDENCIES_SCRIPT), *map(str, arguments)],
        cwd=directory,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )


def _has_chinese(text):
    return any("\u4e00" <= character <= "\u9fff" for character in text)


@pytest.mark.parametrize("absolute_argument", [True, False], ids=["absolute", "relative"])
def test_local_cli_uses_model_directory_and_observes_filesystem_repairs(
    tmp_path, monkeypatch, absolute_argument
):
    buffer_uri = "几何/%252e%252e/mesh%25.bin?download=%2F#网格"
    image_uri = "贴图/木%20纹%3Fv%23map%25.png?cache=1#base"
    relative_paths = ["几何/%2e%2e/mesh%.bin", "贴图/木 纹?v#map%.png"]
    model = _write_model(
        tmp_path / "共享 模型",
        {
            "asset": {"version": "2.0"},
            "buffers": [{"uri": buffer_uri, "byteLength": 4}],
            "images": [{"uri": image_uri}],
        },
    )
    source = model.read_bytes()
    modified = model.stat().st_mtime_ns
    directory = tmp_path / "任意 工作目录"
    directory.mkdir()
    monkeypatch.chdir(directory)
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(tmp_path / "不应使用"))
    argument = model if absolute_argument else os.path.relpath(model, directory)

    inspected = inspect_local_gltf_dependencies(argument)
    missing = _run_cli(directory, argument, "--json")

    assert missing.returncode == 1, missing.stderr
    assert missing.stderr == ""
    assert json.loads(missing.stdout) == inspected
    assert inspected["model"] == str(model)
    assert inspected["dependencies"] == [
        {"kind": kind, "index": 0, "path": path, "status": "missing"}
        for kind, path in zip(("buffer", "image"), relative_paths)
    ]
    assert inspected["missing_files"] == relative_paths
    assert inspected["repair_items"] == [
        {
            "model": str(model),
            "uri": uri,
            "expected_path": str(model.parent / path),
        }
        for uri, path in zip((buffer_uri, image_uri), relative_paths)
    ]
    for item in inspected["repair_items"]:
        for value in item.values():
            assert value in inspected["repair_text"]
    plain = _run_cli(directory, argument)
    assert plain.returncode == 1, plain.stderr
    assert inspected["repair_text"] in plain.stdout
    assert set(model.parent.rglob("*")) == {model}
    assert not (tmp_path / "不应使用").exists()

    for item in inspected["repair_items"]:
        dependency = Path(item["expected_path"])
        dependency.parent.mkdir(parents=True, exist_ok=True)
        dependency.write_bytes(b"resource")

    complete = _run_cli(directory, argument, "--json")
    assert complete.returncode == 0, complete.stderr
    result = json.loads(complete.stdout)
    assert [item["status"] for item in result["dependencies"]] == ["present", "present"]
    assert result["missing_files"] == []
    assert result["repair_items"] == []
    assert model.read_bytes() == source
    assert model.stat().st_mtime_ns == modified
    assert all((model.parent / path).read_bytes() == b"resource" for path in relative_paths)


def test_uploaded_repair_items_are_relative_to_configured_root_and_preserve_uri(
    client, tmp_path, monkeypatch
):
    files_root = tmp_path / "服务器 私有模型目录"
    monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    filename = "上传 装配.gltf"
    uris = ["./几何/mesh%2525.bin?version=1#mesh", "贴图/a%20b.png?cache=2#base"]
    paths = ["几何/mesh%25.bin", "贴图/a b.png"]
    source = json.dumps(
        {
            "asset": {"version": "2.0"},
            "buffers": [{"uri": uris[0]}],
            "images": [{"uri": uris[1]}],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    uploaded = client.put(
        "/api/assets/EQ-STK-101-003/model", files={"file": (filename, source)}
    )
    assert uploaded.status_code == 200, uploaded.text
    model_id = int(uploaded.json()["download_url"].split("/")[-2])
    endpoint = f"/api/asset-models/{model_id}/dependencies"

    missing = client.get(endpoint)

    assert missing.status_code == 200, missing.text
    result = missing.json()
    assert result["repair_items"] == [
        {"model": filename, "uri": uri, "expected_path": f"{model_id}/{path}"}
        for uri, path in zip(uris, paths)
    ]
    assert result["missing_files"] == paths
    assert result["dependencies"] == [
        {"kind": kind, "index": 0, "path": path, "status": "missing"}
        for kind, path in zip(("buffer", "image"), paths)
    ]
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)
    for item in result["repair_items"]:
        for value in item.values():
            assert value in result["repair_text"]
    assert not files_root.exists()

    for item in result["repair_items"]:
        dependency = files_root / item["expected_path"]
        dependency.parent.mkdir(parents=True, exist_ok=True)
        dependency.write_bytes(b"restored")

    restored = client.get(endpoint)
    assert restored.status_code == 200, restored.text
    assert restored.json()["repair_items"] == []
    assert restored.json()["missing_files"] == []
    assert [item["status"] for item in restored.json()["dependencies"]] == [
        "present",
        "present",
    ]
    assert client.get(uploaded.json()["download_url"]).content == source


def test_local_boundary_checks_hide_outside_references_without_repairing_them(tmp_path):
    private = tmp_path / "private.bin"
    private.write_bytes(b"outside-content-must-not-be-disclosed")
    model = _write_model(
        tmp_path / "模型",
        {
            "buffers": [
                {"uri": "../private.bin"},
                {"uri": "%2e%2e/private.bin"},
                {"uri": "linked.bin"},
                {"uri": str(private)},
            ]
        },
    )
    (model.parent / "linked.bin").symlink_to(private)
    original = model.read_bytes()
    before = set(tmp_path.rglob("*"))

    inspected = inspect_local_gltf_dependencies(model)
    completed = _run_cli(tmp_path, model, "--json")

    assert completed.returncode == 1, completed.stderr
    assert json.loads(completed.stdout) == inspected
    assert [item["status"] for item in inspected["dependencies"]] == ["blocked"] * 4
    assert inspected["missing_files"] == []
    assert inspected["repair_items"] == []
    assert str(private) not in completed.stdout
    assert private.read_text() not in completed.stdout
    assert model.read_bytes() == original
    assert private.read_bytes() == b"outside-content-must-not-be-disclosed"
    assert set(tmp_path.rglob("*")) == before


def test_embedded_and_remote_references_are_not_local_repair_requests(
    tmp_path, monkeypatch
):
    model = _write_model(
        tmp_path / "模型",
        {
            "buffers": [
                {"uri": "data:application/octet-stream;base64,bWVzaA=="},
                {"uri": "https://example.invalid/mesh.bin?raw=1#mesh"},
            ],
            "images": [
                {"bufferView": 0, "mimeType": "image/png"},
                {"uri": "data:image/png;base64,cGl4ZWw="},
                {"uri": "//example.invalid/texture.png"},
            ],
        },
    )

    def reject_network(*arguments, **keywords):
        pytest.fail("Local dependency inspection must not contact remote hosts")

    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(socket.socket, "connect", reject_network)
    result = inspect_local_gltf_dependencies(model)

    assert [item["status"] for item in result["dependencies"]] == [
        "embedded",
        "remote",
        "embedded",
        "embedded",
        "remote",
    ]
    assert result["dependencies"][1]["path"] == (
        "https://example.invalid/mesh.bin?raw=1#mesh"
    )
    assert result["missing_files"] == []
    assert result["repair_items"] == []
    completed = _run_cli(tmp_path, model, "--json")
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == result
    assert set(model.parent.rglob("*")) == {model}


@pytest.mark.parametrize("invalid_kind", ["missing", "directory", "json", "extension"])
def test_cli_invalid_models_exit_two_with_safe_chinese_errors(tmp_path, invalid_kind):
    model = tmp_path / "无效 模型.gltf"
    if invalid_kind == "directory":
        model.mkdir()
    elif invalid_kind == "json":
        model.write_bytes(b'{"buffers": [PRIVATE-MODEL-CONTENT')
    elif invalid_kind == "extension":
        model = tmp_path / "模型.glb"
        model.write_bytes(b"PRIVATE-MODEL-CONTENT")

    completed = _run_cli(tmp_path, model, "--json")

    assert completed.returncode == 2
    message = completed.stdout + completed.stderr
    assert _has_chinese(message)
    assert "Traceback" not in message
    assert "PRIVATE-MODEL-CONTENT" not in message


def test_cli_help_and_argument_errors_are_chinese(tmp_path):
    help_result = _run_cli(tmp_path, "--help")
    assert help_result.returncode == 0
    assert "--json" in help_result.stdout
    assert ".gltf" in help_result.stdout
    assert _has_chinese(help_result.stdout)
    assert all(str(status) in help_result.stdout for status in (0, 1, 2))

    for arguments in ((), ("--not-a-real-option",)):
        completed = _run_cli(tmp_path, *arguments)
        assert completed.returncode == 2
        assert _has_chinese(completed.stdout + completed.stderr)
        assert "Traceback" not in completed.stdout + completed.stderr
