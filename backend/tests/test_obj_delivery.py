"""Read-only OBJ dependency inspection and self-contained delivery packages."""

import json
import socket
import subprocess
import sys
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from app.database import db_session

from spatial_asset_hub.asset_models import obj_dependencies
from spatial_asset_hub.asset_models.obj_dependencies import (
    build_obj_delivery,
    inspect_obj_dependencies,
)

ASSET_ID = "EQ-STK-101-003"
MANIFEST = "交付清单.txt"
GEOMETRY = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
PRIVATE_CONTENT = b"private-content-must-not-be-read-or-packaged"


def _write_files(root, files):
    for relative, content in files.items():
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def _assert_files_unchanged(root, files):
    for relative, content in files.items():
        assert (root / relative).read_bytes() == content


def _upload_obj(client, source, filename="assembly.obj"):
    response = client.put(
        f"/api/assets/{ASSET_ID}/model", files={"file": (filename, source)}
    )
    assert response.status_code == 200, response.text
    return int(response.json()["download_url"].split("/")[-2])


def _assert_uploaded_original(client, model_id, source):
    with db_session(client.app.state.db_path) as connection:
        row = connection.execute(
            "SELECT original FROM asset_models WHERE id = ?", (model_id,)
        ).fetchone()
    assert bytes(row["original"]) == source
    assert client.get(f"/api/asset-models/{model_id}/download").content == source


@pytest.mark.parametrize("configured_root", [False, True], ids=["default", "env"])
def test_obj_api_packages_only_references_with_chinese_manifest(
    client, tmp_path, monkeypatch, configured_root
):
    files_root = tmp_path / (
        "external-model-files" if configured_root else "model-files"
    )
    if configured_root:
        monkeypatch.setenv("SPATIAL_HUB_MODEL_FILES_ROOT", str(files_root))
    else:
        monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    filename = "装配模型.OBJ"
    source = b'mtllib "materials/body material.mtl"\n' + GEOMETRY
    model_id = _upload_obj(client, source, filename)
    root = files_root / str(model_id)
    referenced = {
        "materials/body material.mtl": (
            'newmtl body\nmap_Kd "../textures/贴图 one.png"\n'.encode("utf-8")
        ),
        "textures/贴图 one.png": b"raw texture bytes; no image decoding required",
    }
    unreferenced = {
        "unused.mtl": PRIVATE_CONTENT,
        "textures/not-referenced.png": PRIVATE_CONTENT,
    }
    _write_files(root, {**referenced, **unreferenced})
    _write_files(files_root / str(model_id + 1000), {"private.bin": PRIVATE_CONTENT})

    response = client.get(f"/api/asset-models/{model_id}/dependencies")

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    report = response.json()
    assert report["model_id"] == model_id
    assert report["filename"] == filename
    assert report["ready"] is True
    assert report["missing_files"] == []
    assert [item["path"] for item in report["dependencies"]] == list(referenced)
    assert {item["status"] for item in report["dependencies"]} == {"present"}

    delivery = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert delivery.status_code == 200, delivery.text
    assert delivery.headers["content-type"] == "application/zip"
    assert delivery.headers["cache-control"] == "private, no-store"
    assert delivery.headers["x-content-type-options"] == "nosniff"
    assert delivery.headers["content-disposition"] == (
        f"attachment; filename*=UTF-8''model-{model_id}-offline-package.zip"
    )
    with ZipFile(BytesIO(delivery.content)) as archive:
        assert archive.namelist() == [filename, *referenced, MANIFEST]
        assert archive.read(filename) == source
        for relative, content in referenced.items():
            assert archive.read(relative) == content
        manifest = archive.read(MANIFEST).decode("utf-8")
    assert "OBJ 交付清单" in manifest
    assert filename in manifest
    assert "完整解压" in manifest
    assert "引用" in manifest
    assert PRIVATE_CONTENT not in delivery.content
    assert str(tmp_path) not in manifest
    _assert_files_unchanged(root, {**referenced, **unreferenced})
    _assert_uploaded_original(client, model_id, source)


@pytest.mark.parametrize("missing_kind", ["material", "texture"])
def test_obj_api_missing_files_report_source_line_reference_and_recheck_repairs(
    client, tmp_path, monkeypatch, missing_kind
):
    monkeypatch.delenv("SPATIAL_HUB_MODEL_FILES_ROOT", raising=False)
    source = b"# fixture\nmtllib materials/body.mtl\n" + GEOMETRY
    model_id = _upload_obj(client, source)
    root = tmp_path / "model-files" / str(model_id)
    files = {
        "materials/body.mtl": (
            b"# fixture\nnewmtl body\nmap_Kd ../textures/albedo.png\n"
        ),
        "textures/albedo.png": b"texture bytes",
    }
    missing_path = (
        "materials/body.mtl"
        if missing_kind == "material"
        else "textures/albedo.png"
    )
    _write_files(root, {path: data for path, data in files.items() if path != missing_path})

    response = client.get(f"/api/asset-models/{model_id}/dependencies")

    assert response.status_code == 200, response.text
    report = response.json()
    expected = {
        "kind": missing_kind,
        "source": "assembly.obj" if missing_kind == "material" else "materials/body.mtl",
        "line": 2 if missing_kind == "material" else 3,
        "reference": (
            "materials/body.mtl"
            if missing_kind == "material"
            else "../textures/albedo.png"
        ),
        "path": missing_path,
        "status": "missing",
    }
    missing = [item for item in report["dependencies"] if item["status"] == "missing"]
    assert len(missing) == 1
    assert {key: missing[0][key] for key in expected} == expected
    assert report["ready"] is False
    assert report["missing_files"] == [missing_path]
    assert f"{expected['source']}:{expected['line']}" in report["repair_text"]
    assert expected["reference"] in report["repair_text"]
    assert missing_path in report["repair_text"]

    delivery = client.get(f"/api/asset-models/{model_id}/offline-package")

    assert delivery.status_code == 409, delivery.text
    detail = delivery.json()["detail"]
    assert detail["missing_files"] == [missing_path]
    assert f"{expected['source']}:{expected['line']}" in detail["repair_text"]
    assert str(tmp_path) not in json.dumps(detail, ensure_ascii=False)
    _assert_uploaded_original(client, model_id, source)

    _write_files(root, {missing_path: files[missing_path]})
    repaired = client.get(f"/api/asset-models/{model_id}/dependencies")
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["ready"] is True
    delivery = client.get(f"/api/asset-models/{model_id}/offline-package")
    assert delivery.status_code == 200, delivery.text
    _assert_files_unchanged(root, files)
    _assert_uploaded_original(client, model_id, source)


@pytest.mark.parametrize(
    "texture_command",
    [
        "map_Kd -s 1 2 3 -o -1 0 -t 0.1 0.2 0.3 -clamp on",
        "map_Ks -mm 0 1 -blendu on -blendv off -cc on",
        "map_Bump -bm 0.4 -imfchan r -boost 1 -texres 512",
        "refl -type sphere -halo -colorspace sRGB",
        "bump -bm 1",
        "disp",
        "decal",
        "norm",
    ],
)
def test_obj_bom_continuations_multiple_materials_spaces_and_texture_options(
    tmp_path, texture_command
):
    root = tmp_path / "asset"
    model_path = "models/装配.obj"
    source = (
        '\ufeff# fixture\nmtllib "../materials/main material.mtl" \\\n'
        ' "../materials/第二材质.mtl"\n'
    ).encode("utf-8") + GEOMETRY
    files = {
        model_path: source,
        "materials/main material.mtl": (
            f'\ufeff# fixture\nnewmtl body\n{texture_command} \\\n'
            ' "../textures/贴图 one.png"\n'
        ).encode("utf-8"),
        "materials/第二材质.mtl": "\ufeffnewmtl second\nKd 1 1 1\n".encode("utf-8"),
        "textures/贴图 one.png": b"original texture bytes\x00\xff",
    }
    _write_files(root, files)

    inspected = inspect_obj_dependencies("装配.obj", source, root, model_path=model_path)
    report, delivery = build_obj_delivery("装配.obj", source, root, model_path=model_path)

    assert report == inspected
    assert report["ready"] is True
    assert [
        (item["source"], item["line"], item["reference"], item["path"])
        for item in report["dependencies"]
    ] == [
        (model_path, 2, "../materials/main material.mtl", "materials/main material.mtl"),
        (
            "materials/main material.mtl",
            3,
            "../textures/贴图 one.png",
            "textures/贴图 one.png",
        ),
        (model_path, 2, "../materials/第二材质.mtl", "materials/第二材质.mtl"),
    ]
    with ZipFile(BytesIO(delivery)) as archive:
        assert set(archive.namelist()) == {*files, MANIFEST}
        for relative, content in files.items():
            assert archive.read(relative) == content
    _assert_files_unchanged(root, files)


@pytest.mark.parametrize("kind", ["material", "texture"])
@pytest.mark.parametrize(
    ("unsafe_case", "status"),
    [
        ("parent", "blocked"),
        ("absolute", "blocked"),
        ("windows", "blocked"),
        ("normalized-drive", "blocked"),
        ("https", "remote"),
        ("network", "remote"),
        ("symlink-outside", "blocked"),
        ("symlink-inside", "blocked"),
        ("symlink-directory", "blocked"),
    ],
)
def test_obj_unsafe_dependencies_are_never_read_or_packaged(
    tmp_path, monkeypatch, kind, unsafe_case, status
):
    root = tmp_path / "asset"
    outside = tmp_path / "private.bin"
    outside.write_bytes(PRIVATE_CONTENT)
    files = {"private.bin": PRIVATE_CONTENT, "C:/private.bin": PRIVATE_CONTENT}
    _write_files(root, files)
    prefix = "../" if kind == "texture" else ""
    references = {
        "parent": prefix + "../private.bin",
        "absolute": str(outside),
        "windows": "C:/server/private.bin",
        "normalized-drive": prefix + "a/../C:/private.bin",
        "https": "https://example.invalid/private.bin",
        "network": "//example.invalid/share/private.bin",
        "symlink-outside": prefix + "linked.bin",
        "symlink-inside": prefix + "linked.bin",
        "symlink-directory": prefix + "linked/private.bin",
    }
    if unsafe_case.startswith("symlink"):
        if unsafe_case == "symlink-directory":
            (root / "linked").symlink_to(tmp_path, target_is_directory=True)
        else:
            target = outside if unsafe_case == "symlink-outside" else root / "private.bin"
            (root / "linked.bin").symlink_to(target)
    reference = references[unsafe_case]
    if kind == "material":
        source = f'mtllib "{reference}"\n'.encode("utf-8") + GEOMETRY
        readable = set()
    else:
        source = b"mtllib materials/body.mtl\n" + GEOMETRY
        material = f'newmtl body\nmap_Kd "{reference}"\n'.encode("utf-8")
        files["materials/body.mtl"] = material
        _write_files(root, {"materials/body.mtl": material})
        readable = {"materials/body.mtl"}
    files["assembly.obj"] = source
    _write_files(root, {"assembly.obj": source})
    original_open = obj_dependencies._open_relative

    @contextmanager
    def forbid_unsafe_reads(asset_root, relative):
        with original_open(asset_root, relative) as stream:
            assert relative in readable, f"Unsafe dependency was opened: {relative}"
            yield stream

    def forbid_network(*arguments, **keywords):
        pytest.fail("OBJ inspection and delivery must never access the network")

    monkeypatch.setattr(obj_dependencies, "_open_relative", forbid_unsafe_reads)
    monkeypatch.setattr(socket, "getaddrinfo", forbid_network)
    monkeypatch.setattr(socket.socket, "connect", forbid_network)

    inspected = inspect_obj_dependencies("assembly.obj", source, root)
    report, delivery = build_obj_delivery("assembly.obj", source, root)

    assert inspected == report
    assert report["ready"] is False
    assert delivery is None
    dependency = report["dependencies"][-1]
    assert dependency["kind"] == kind
    assert dependency["reference"] == reference
    assert dependency["status"] == status
    assert report["missing_files"] == []
    assert dependency in report["unpackaged_files"]
    assert PRIVATE_CONTENT.decode() not in json.dumps(report, ensure_ascii=False)
    assert outside.read_bytes() == PRIVATE_CONTENT
    _assert_files_unchanged(root, files)


@pytest.mark.parametrize("conflicting_path", [MANIFEST, f"{MANIFEST}/albedo.png"])
def test_obj_manifest_file_and_directory_collisions_block_delivery(
    tmp_path, conflicting_path
):
    source = b"mtllib materials/body.mtl\n" + GEOMETRY
    files = {
        "assembly.obj": source,
        "materials/body.mtl": (
            f'newmtl body\nmap_Kd "../{conflicting_path}"\n'.encode("utf-8")
        ),
        conflicting_path: b"texture bytes must not replace the delivery manifest",
    }
    _write_files(tmp_path, files)

    report, delivery = build_obj_delivery("assembly.obj", source, tmp_path)

    assert report["ready"] is False
    assert delivery is None
    assert report["dependencies"][-1]["status"] == "blocked"
    assert "冲突" in report["dependencies"][-1]["reason"]
    _assert_files_unchanged(tmp_path, files)


@pytest.mark.parametrize("model_path", [MANIFEST, f"{MANIFEST}/assembly.obj"])
def test_obj_main_model_cannot_replace_or_contain_the_manifest(tmp_path, model_path):
    with pytest.raises(ValueError):
        build_obj_delivery("assembly.obj", GEOMETRY, tmp_path, model_path=model_path)


@pytest.mark.parametrize("trailing_statement", [b"# ignored comment\\", b"v 0 0 0\\"])
def test_obj_non_reference_trailing_continuations_do_not_create_dependencies(
    tmp_path, trailing_statement
):
    source = GEOMETRY + trailing_statement

    report, delivery = build_obj_delivery("assembly.obj", source, tmp_path)

    assert report["ready"] is True
    assert report["dependencies"] == []
    with ZipFile(BytesIO(delivery)) as archive:
        assert archive.namelist() == ["assembly.obj", MANIFEST]
        assert archive.read("assembly.obj") == source


def test_obj_cli_creates_new_zip_never_overwrites_and_leaves_no_incomplete_package(
    tmp_path,
):
    root = tmp_path / "asset"
    model_path = "models/装配.obj"
    source = b"mtllib ../materials/body.mtl\n" + GEOMETRY
    files = {
        model_path: source,
        "materials/body.mtl": b"newmtl body\nmap_Kd ../textures/albedo.png\n",
        "textures/albedo.png": b"original texture bytes\x00\xff",
    }
    _write_files(root, files)
    output = tmp_path / "新交付包.zip"
    command = [
        sys.executable,
        "-m",
        "spatial_asset_hub.asset_models.obj_dependencies",
        str(root / model_path),
        "--root",
        str(root),
        "--json",
        "--output",
    ]

    def run_cli(destination):
        return subprocess.run(
            [*command, str(destination)],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    completed = run_cli(output)

    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["ready"] is True
    assert report["output"] == str(output)
    original_package = output.read_bytes()
    with ZipFile(BytesIO(original_package)) as archive:
        assert set(archive.namelist()) == {*files, MANIFEST}
        for relative, content in files.items():
            assert archive.read(relative) == content
        assert "OBJ 交付清单" in archive.read(MANIFEST).decode("utf-8")

    repeated = run_cli(output)

    assert repeated.returncode == 2
    assert "错误" in repeated.stderr
    assert output.read_bytes() == original_package
    _assert_files_unchanged(root, files)

    missing_output = tmp_path / "缺件不交付.zip"
    (root / "textures/albedo.png").unlink()
    incomplete = run_cli(missing_output)

    assert incomplete.returncode == 1, incomplete.stderr
    incomplete_report = json.loads(incomplete.stdout)
    assert incomplete_report["ready"] is False
    assert incomplete_report["missing_files"] == ["textures/albedo.png"]
    assert "materials/body.mtl:2" in incomplete_report["repair_text"]
    assert not missing_output.exists()
    assert output.read_bytes() == original_package
    _assert_files_unchanged(
        root, {path: data for path, data in files.items() if path != "textures/albedo.png"}
    )
