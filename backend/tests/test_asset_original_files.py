from __future__ import annotations

import csv
import hashlib
import sqlite3
from io import BytesIO, StringIO
from pathlib import PurePosixPath
from urllib.parse import quote
from zipfile import ZipFile

import pytest
from app.database import db_session
from PIL import Image

from spatial_asset_hub import asset_files
from spatial_asset_hub.asset_files import api as asset_files_api

IMAGE_ASSET_ID = "EQ-STK-101-003"


def _seeded_asset_ids(client, count: int = 2) -> list[str]:
    response = client.get("/api/assets")
    assert response.status_code == 200
    asset_ids = [asset["asset_id"] for asset in response.json()]
    assert len(asset_ids) >= count
    return asset_ids[:count]


def _upload_original(
    client,
    asset_id: str,
    tmp_path,
    filename: str,
    content: bytes,
    content_type: str = "text/csv",
):
    source = tmp_path / f"{asset_id.replace('/', '_')}-{filename}"
    source.write_bytes(content)
    with source.open("rb") as file:
        response = client.put(
            f"/api/assets/{quote(asset_id, safe='')}/original-file",
            files={"file": (filename, file, content_type)},
        )
    assert response.status_code == 200, response.text
    return response


def test_original_file_upload_and_download_preserve_bytes(client, tmp_path):
    asset_id = _seeded_asset_ids(client, count=1)[0]
    original = b"original-record\x00\xff\n"
    _upload_original(client, asset_id, tmp_path, "instrument-record.csv", original)

    downloaded = client.get(f"/api/assets/{asset_id}/original-file")
    assert downloaded.status_code == 200
    assert downloaded.content == original
    assert downloaded.headers["X-Content-Type-Options"] == "nosniff"


def test_duplicate_review_groups_identical_uploaded_originals_read_only(
    client, tmp_path
):
    first_asset_id, second_asset_id, unique_asset_id = _seeded_asset_ids(
        client, count=3
    )
    duplicate_bytes = b"shared-original-file\x00\xff"
    _upload_original(client, first_asset_id, tmp_path, "first.csv", duplicate_bytes)
    _upload_original(client, second_asset_id, tmp_path, "second.csv", duplicate_bytes)
    _upload_original(client, unique_asset_id, tmp_path, "unique.csv", b"different")

    response = client.get("/api/assets/duplicate-review")

    assert response.status_code == 200
    groups = response.json()["groups"]
    assert len(groups) == 1
    assert groups[0]["sha256"] == hashlib.sha256(duplicate_bytes).hexdigest()
    assert groups[0]["size_bytes"] == len(duplicate_bytes)
    assert groups[0]["match_basis"] == "sha256+size"
    assert groups[0]["files"] == [
        {
            "asset_id": first_asset_id,
            "file_name": "first.csv",
            "path": f"/api/assets/{quote(first_asset_id, safe='')}/original-file",
        },
        {
            "asset_id": second_asset_id,
            "file_name": "second.csv",
            "path": f"/api/assets/{quote(second_asset_id, safe='')}/original-file",
        },
    ]
    assert client.get(f"/api/assets/{first_asset_id}/original-file").content == duplicate_bytes


def test_duplicate_review_uses_encoded_asset_id_paths(client, tmp_path):
    source_asset_id = IMAGE_ASSET_ID
    duplicate_asset_id = "图片 #1+测试"
    source = b"same bytes"
    with db_session(client.app.state.db_path) as conn:
        conn.execute(
            """INSERT INTO room_assets (asset_id, name, asset_type, assigned_room_id)
               SELECT ?, '图片示例', asset_type, assigned_room_id FROM room_assets WHERE asset_id = ?""",
            (duplicate_asset_id, source_asset_id),
        )
    _upload_original(client, source_asset_id, tmp_path, "source.bin", source)
    _upload_original(client, duplicate_asset_id, tmp_path, "copy.bin", source)

    response = client.get("/api/assets/duplicate-review")

    assert response.status_code == 200
    files = response.json()["groups"][0]["files"]
    paths_by_id = {item["asset_id"]: item["path"] for item in files}
    assert paths_by_id[duplicate_asset_id] == (
        f"/api/assets/{quote(duplicate_asset_id, safe='')}/original-file"
    )


def test_asset_type_inventory_lists_file_metadata_and_preserves_original_bytes(
    client, tmp_path
):
    first_asset_id, second_asset_id = _seeded_asset_ids(client, count=2)
    original_sources = {
        first_asset_id: b"original with extension\x00\xff",
        second_asset_id: b"original without extension\x00\xff",
    }
    model_sources = {
        first_asset_id: b"model with extension\x00\xff",
        second_asset_id: b"model without extension\x00\xff",
    }
    model_download_paths = {}
    _upload_original(client, first_asset_id, tmp_path, "inspection.CSV", original_sources[first_asset_id])
    _upload_original(client, second_asset_id, tmp_path, "readme", original_sources[second_asset_id])
    for asset_id, filename in ((first_asset_id, "assembly.PLY"), (second_asset_id, "model")):
        uploaded = client.put(
            f"/api/assets/{quote(asset_id, safe='')}/model",
            files={"file": (filename, model_sources[asset_id], "application/octet-stream")},
        )
        assert uploaded.status_code == 200, uploaded.text
        model_download_paths[asset_id] = uploaded.json()["download_url"]

    route = next(
        route
        for route in client.app.routes
        if getattr(route, "path", None) == "/api/assets/type-inventory"
    )
    database_dependency = next(
        dependency.call
        for dependency in route.dependant.dependencies
        if dependency.name == "conn"
    )

    def deny_blob_reads(action, table, column, database, source):
        if action == sqlite3.SQLITE_READ and (
            (table == "asset_original_files" and column == "file_data")
            or (table == "asset_models" and column == "original")
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def metadata_only_db():
        with db_session(client.app.state.db_path) as conn:
            conn.set_authorizer(deny_blob_reads)
            yield conn

    previous_override = client.app.dependency_overrides.get(database_dependency)
    client.app.dependency_overrides[database_dependency] = metadata_only_db
    try:
        response = client.get("/api/assets/type-inventory")
    finally:
        if previous_override is None:
            client.app.dependency_overrides.pop(database_dependency, None)
        else:
            client.app.dependency_overrides[database_dependency] = previous_override

    assert response.status_code == 200
    files = response.json()["files"]
    expected = {
        (first_asset_id, "原文件"): {
            "file_name": "inspection.CSV",
            "file_type": "csv",
            "path": f"/api/assets/{quote(first_asset_id, safe='')}/original-file",
        },
        (second_asset_id, "原文件"): {
            "file_name": "readme",
            "file_type": "无扩展名",
            "path": f"/api/assets/{quote(second_asset_id, safe='')}/original-file",
        },
        (first_asset_id, "三维模型"): {
            "file_name": "assembly.PLY",
            "file_type": "ply",
        },
        (second_asset_id, "三维模型"): {
            "file_name": "model",
            "file_type": "无扩展名",
        },
    }
    assert len(files) == len(expected)
    for file in files:
        key = (file["asset_id"], file["category"])
        assert key in expected
        assert set(file) == {
            "asset_id",
            "asset_name",
            "file_name",
            "file_type",
            "path",
            "category",
        }
        assert file["asset_name"] == client.get(
            f"/api/assets/{quote(file['asset_id'], safe='')}"
        ).json()["name"]
        assert {field: file[field] for field in ("file_name", "file_type")} == {
            field: expected[key][field] for field in ("file_name", "file_type")
        }
        if key[1] == "原文件":
            assert file["path"] == expected[key]["path"]
            assert client.get(file["path"]).content == original_sources[file["asset_id"]]
        else:
            assert file["path"] == model_download_paths[file["asset_id"]]
            assert client.get(file["path"]).content == model_sources[file["asset_id"]]


@pytest.mark.parametrize("role", ["requester", "auditor"])
def test_asset_type_inventory_requires_duplicate_review_roles(
    client, authenticated_client_factory, role
):
    with authenticated_client_factory(
        client.app, f"{role}.test", f"synthetic-{role}-pass"
    ) as requester:
        assert requester.get("/api/assets/type-inventory").status_code == 200

    client.cookies.clear()
    assert client.get("/api/assets/type-inventory").status_code == 401


def test_asset_inventory_csv_exports_ordered_metadata_and_sanitizes_cells(client):
    previewable_asset_id, non_previewable_asset_id, no_model_asset_id = _seeded_asset_ids(
        client, count=3
    )
    with db_session(client.app.state.db_path) as conn:
        conn.execute(
            "UPDATE room_assets SET name = ? WHERE asset_id = ?",
            ("=1+1", previewable_asset_id),
        )
        conn.executemany(
            """INSERT INTO asset_models (asset_id, filename, triangle_count, original)
               VALUES (?, ?, ?, ?)""",
            [
                (previewable_asset_id, "=unsafe.STL", 12, b"stl model bytes"),
                (non_previewable_asset_id, 'mesh, "scan".obj', 0, b"obj bytes"),
            ],
        )

    missing_asset_id = "EQ-SYNTHETIC-MISSING-001"
    response = client.post(
        "/api/assets/inventory/export.csv",
        json={
            "asset_ids": [
                non_previewable_asset_id,
                missing_asset_id,
                previewable_asset_id,
                no_model_asset_id,
                non_previewable_asset_id,
            ]
        },
    )

    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''%E8%B5%84%E4%BA%A7%E6%B8%85%E5%8D%95.csv"
    )
    csv_text = response.content.decode("utf-8-sig")
    assert all(line.endswith("\r\n") for line in csv_text.splitlines(keepends=True))
    rows = list(csv.reader(StringIO(csv_text)))
    assert rows[0] == [
        "资产编号",
        "资产名称",
        "文件名",
        "文件格式",
        "文件大小（字节）",
        "当前预览状态",
    ]
    assert rows[1:] == [
        [
            non_previewable_asset_id,
            client.get(f"/api/assets/{quote(non_previewable_asset_id, safe='')}").json()["name"],
            'mesh, "scan".obj',
            "OBJ",
            str(len(b"obj bytes")),
            "不可预览",
        ],
        [
            previewable_asset_id,
            "'=1+1",
            "'=unsafe.STL",
            "STL",
            str(len(b"stl model bytes")),
            "可预览",
        ],
        [
            no_model_asset_id,
            client.get(f"/api/assets/{quote(no_model_asset_id, safe='')}").json()["name"],
            "",
            "",
            "",
            "无模型",
        ],
    ]


def test_asset_inventory_csv_empty_selection_returns_header_only(client):
    response = client.post("/api/assets/inventory/export.csv", json={"asset_ids": []})

    assert response.status_code == 200
    rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))
    assert rows == [
        [
            "资产编号",
            "资产名称",
            "文件名",
            "文件格式",
            "文件大小（字节）",
            "当前预览状态",
        ]
    ]


@pytest.mark.parametrize("role", ["requester", "auditor"])
def test_asset_inventory_csv_allows_requester_and_auditor_roles(
    client, authenticated_client_factory, role
):
    with authenticated_client_factory(
        client.app, f"{role}.test", f"synthetic-{role}-pass"
    ) as role_client:
        response = role_client.post(
            "/api/assets/inventory/export.csv", json={"asset_ids": []}
        )

    assert response.status_code == 200


def test_original_file_upload_sanitizes_filename_and_enforces_size_limit(
    client, monkeypatch
):
    asset_id = _seeded_asset_ids(client, count=1)[0]
    monkeypatch.setattr(asset_files_api, "MAX_FILE_SIZE", 4)

    uploaded = client.put(
        f"/api/assets/{asset_id}/original-file",
        files={"file": ("../../unsafe.csv", b"1234", "text/csv")},
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["file_name"] == "unsafe.csv"

    response = client.put(
        f"/api/assets/{asset_id}/original-file",
        files={"file": ("../../unsafe.csv", b"12345", "text/csv")},
    )

    assert response.status_code == 413


def test_batch_download_reports_missing_items_and_deduplicates_ids(client, tmp_path):
    first_asset_id, second_asset_id, unuploaded_asset_id = _seeded_asset_ids(
        client, count=3
    )
    first_bytes = b"calibration-record-one\x00"
    second_bytes = b"calibration-record-two\xff"
    first_detail = client.get(f"/api/assets/{first_asset_id}").json()
    unuploaded_detail = client.get(f"/api/assets/{unuploaded_asset_id}").json()
    tagged = client.patch(
        f"/api/assets/{first_asset_id}/tags",
        json={"tags": ["calibration", "fragile"]},
    )
    assert tagged.status_code == 200
    _upload_original(client, first_asset_id, tmp_path, "inspection.csv", first_bytes)
    _upload_original(client, second_asset_id, tmp_path, "inspection.csv", second_bytes)

    missing_asset_id = "EQ-SYNTHETIC-MISSING-001"
    response = client.post(
        "/api/assets/original-files/batch-download",
        json={
            "asset_ids": [
                first_asset_id,
                first_asset_id,
                missing_asset_id,
                second_asset_id,
                unuploaded_asset_id,
            ]
        },
    )
    assert response.status_code == 200
    assert response.headers["X-Missing-Asset-Ids"] == (
        f"{missing_asset_id},{unuploaded_asset_id}"
    )
    assert response.headers["X-Exported-Count"] == "2"

    with ZipFile(BytesIO(response.content)) as archive:
        members = archive.namelist()
        assert members.count("导出说明.csv") == 1
        file_members = [member for member in members if member != "导出说明.csv"]
        assert len(file_members) == 2
        basenames = [PurePosixPath(member).name for member in file_members]
        assert len(set(basenames)) == 2
        assert all("inspection" in name and name.endswith(".csv") for name in basenames)
        assert {archive.read(member) for member in file_members} == {
            first_bytes,
            second_bytes,
        }

        report = archive.read("导出说明.csv").decode("utf-8-sig")
        rows = list(csv.DictReader(StringIO(report)))
        assert list(rows[0]) == [
            "资产编号",
            "资产名称",
            "标签",
            "来源/房间",
            "详情链接",
            "归档文件名",
            "导出状态",
        ]
        report_by_id = {row["资产编号"]: row for row in rows}
        first_row = report_by_id[first_asset_id]
        assert first_row["资产名称"] == first_detail["name"]
        assert first_row["标签"] == "calibration、fragile"
        expected_room = (
            f"{first_detail['assigned_room_code']} · {first_detail['assigned_room_name']}"
            if first_detail["assigned_room_code"] and first_detail["assigned_room_name"]
            else "未分配"
        )
        assert first_row["来源/房间"] == expected_room
        assert first_row["详情链接"] == f"/assets/{first_asset_id}"
        assert first_row["归档文件名"] in file_members
        assert first_row["导出状态"] == "已导出"

        second_row = report_by_id[second_asset_id]
        assert second_row["归档文件名"] in file_members
        assert second_row["导出状态"] == "已导出"
        assert report_by_id[missing_asset_id]["资产名称"] == ""
        assert report_by_id[missing_asset_id]["导出状态"] == "资产不存在"
        unuploaded_row = report_by_id[unuploaded_asset_id]
        assert unuploaded_row["资产名称"] == unuploaded_detail["name"]
        assert unuploaded_row["详情链接"] == f"/assets/{unuploaded_asset_id}"
        assert unuploaded_row["导出状态"] == "尚未上传原文件"


def test_batch_download_rejects_empty_selection(client):
    response = client.post(
        "/api/assets/original-files/batch-download", json={"asset_ids": []}
    )
    assert response.status_code == 400


def test_batch_download_exposes_metadata_headers_to_browser(client):
    response = client.post(
        "/api/assets/original-files/batch-download",
        json={"asset_ids": ["EQ-SYNTHETIC-MISSING-001"]},
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 200
    exposed_headers = response.headers["Access-Control-Expose-Headers"].lower().split(", ")
    assert "content-disposition" in exposed_headers
    assert "x-exported-count" in exposed_headers
    assert "x-missing-asset-ids" in exposed_headers


def test_original_file_rejects_asset_path_traversal(client):
    response = client.put(
        "/api/assets/%2E%2E%2Foutside/original-file",
        files={"file": ("outside.csv", b"must-not-be-written", "text/csv")},
    )
    assert response.status_code >= 400


def _image_bytes(
    image_format: str = "PNG",
    size: tuple[int, int] = (640, 480),
    color: str = "red",
) -> bytes:
    output = BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(output, format=image_format)
    return output.getvalue()


def _inventory_asset(client, asset_id: str = IMAGE_ASSET_ID) -> dict:
    detail = client.get(f"/api/assets/{quote(asset_id, safe='')}")
    assert detail.status_code == 200
    room_id = detail.json()["assigned_room_id"]
    inventory = client.get(f"/api/rooms/{room_id}/inventory")
    assert inventory.status_code == 200
    return next(asset for asset in inventory.json()["assets"] if asset["asset_id"] == asset_id)


@pytest.mark.parametrize(
    ("image_format", "filename", "content_type"),
    [
        ("PNG", "photo.png", "image/png"),
        ("JPEG", "照相 #1.jpg", "application/octet-stream"),
    ],
)
def test_original_image_has_real_png_thumbnail_and_preserves_original(
    client, tmp_path, image_format, filename, content_type
):
    source = _image_bytes(image_format)
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, filename, source, content_type)

    preview = _inventory_asset(client)["image_preview"]
    assert preview == {
        "filename": filename,
        "thumbnail_url": f"/api/assets/{IMAGE_ASSET_ID}/original-file/thumbnail",
    }
    response = client.get(preview["thumbnail_url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    with Image.open(BytesIO(response.content)) as thumbnail:
        assert thumbnail.format == "PNG"
        assert thumbnail.size == (320, 240)
        assert thumbnail.info == {}
        red, green, blue, alpha = thumbnail.convert("RGBA").getpixel((160, 120))
        assert red > 240 and green < 20 and blue < 20 and alpha == 255

    original = client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file")
    assert original.status_code == 200
    assert original.content == source
    assert original.headers["content-disposition"].startswith("attachment;")


@pytest.mark.parametrize(
    ("filename", "source", "content_type"),
    [
        ("notes.csv", b"asset,notes\n1,example\n", "text/csv"),
        ("not-an-image.png", b"this is not a PNG", "image/png"),
        ("damaged.jpg", b"\xff\xd8\xff\xe0\x00", "image/jpeg"),
        ("drawing.svg", b'<svg xmlns="http://www.w3.org/2000/svg"/>', "image/svg+xml"),
        ("page.html", b"<html><script>alert(1)</script></html>", "image/png"),
    ],
)
def test_non_images_never_become_embeddable_thumbnails(
    client, tmp_path, filename, source, content_type
):
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, filename, source, content_type)

    assert _inventory_asset(client)["image_preview"] is None
    response = client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file/thumbnail")
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    original = client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file")
    assert original.status_code == 200
    assert original.content == source


def test_original_image_preview_is_null_without_an_original_file(client):
    assert _inventory_asset(client)["image_preview"] is None
    response = client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file/thumbnail")
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/assets/UNKNOWN-ASSET/original-file/thumbnail").status_code == 404


@pytest.mark.parametrize(
    ("source_size", "thumbnail_size"),
    [((1600, 800), (320, 160)), ((800, 1600), (120, 240)), ((60, 40), (60, 40))],
)
def test_original_image_thumbnail_is_bounded_without_stretching_or_upscaling(
    client, tmp_path, source_size, thumbnail_size
):
    _upload_original(
        client, IMAGE_ASSET_ID, tmp_path, "large.png", _image_bytes(size=source_size), "image/png"
    )
    response = client.get(_inventory_asset(client)["image_preview"]["thumbnail_url"])
    assert response.status_code == 200
    with Image.open(BytesIO(response.content)) as thumbnail:
        assert thumbnail.size == thumbnail_size


def test_original_image_thumbnail_honors_exif_without_disclosing_metadata(client, tmp_path):
    output = BytesIO()
    with Image.new("RGB", (200, 100), "red") as image:
        exif = image.getexif()
        exif[274] = 6
        exif[270] = "private image description"
        image.save(output, format="JPEG", exif=exif)
    source = output.getvalue()
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "rotated.jpg", source, "image/jpeg")

    response = client.get(_inventory_asset(client)["image_preview"]["thumbnail_url"])
    assert response.status_code == 200
    with Image.open(BytesIO(response.content)) as thumbnail:
        assert thumbnail.size == (100, 200)
        assert thumbnail.info == {}
        assert not thumbnail.getexif()
    assert client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file").content == source


@pytest.mark.parametrize("limit", ["pixel_limit", "pillow_warning", "pillow_error"])
def test_original_image_pixel_limits_do_not_prevent_original_download(
    client, tmp_path, monkeypatch, limit
):
    source = _image_bytes(size=(11, 10))
    if limit == "pixel_limit":
        monkeypatch.setattr(asset_files, "MAX_IMAGE_PIXELS", 100)
    else:
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100 if limit == "pillow_warning" else 50)
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "oversized.png", source, "image/png")

    assert _inventory_asset(client)["image_preview"] is None
    assert client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file/thumbnail").status_code == 404
    assert client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file").content == source


def test_replacing_original_image_refreshes_thumbnail_and_preserves_model(client, tmp_path):
    model = client.put(
        f"/api/assets/{IMAGE_ASSET_ID}/model",
        files={"file": ("panel.obj", b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")},
    )
    assert model.status_code == 200
    first_source = _image_bytes(color="red")
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "first.png", first_source, "image/png")
    first_asset = _inventory_asset(client)
    assert first_asset["model_preview"] == model.json()
    thumbnail_url = first_asset["image_preview"]["thumbnail_url"]
    first_thumbnail = client.get(thumbnail_url)
    assert first_thumbnail.status_code == 200

    second_source = _image_bytes("JPEG", color="blue")
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "second.jpg", second_source, "image/jpeg")
    second_asset = _inventory_asset(client)
    assert second_asset["image_preview"] == {"filename": "second.jpg", "thumbnail_url": thumbnail_url}
    assert second_asset["model_preview"] == model.json()
    second_thumbnail = client.get(thumbnail_url)
    assert second_thumbnail.status_code == 200
    assert second_thumbnail.headers["cache-control"] == "no-store"
    assert second_thumbnail.content != first_thumbnail.content
    with Image.open(BytesIO(second_thumbnail.content)) as thumbnail:
        red, green, blue, alpha = thumbnail.convert("RGBA").getpixel((160, 120))
        assert blue > 240 and red < 20 and green < 20 and alpha == 255
    assert client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file").content == second_source

    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "notes.csv", b"replacement,record\n")
    final_asset = _inventory_asset(client)
    assert final_asset["image_preview"] is None
    assert final_asset["model_preview"] == model.json()
    assert client.get(thumbnail_url).status_code == 404
    assert client.get(model.json()["thumbnail_url"]).status_code == 200


@pytest.mark.parametrize("role", ["requester", "auditor"])
def test_original_image_thumbnail_preserves_original_file_permissions(
    client, tmp_path, authenticated_client_factory, role
):
    source = _image_bytes()
    _upload_original(client, IMAGE_ASSET_ID, tmp_path, "photo.png", source, "image/png")
    thumbnail_url = _inventory_asset(client)["image_preview"]["thumbnail_url"]
    with authenticated_client_factory(
        client.app, f"{role}.test", f"synthetic-{role}-pass"
    ) as reader:
        assert reader.get(thumbnail_url).status_code == 200
        assert reader.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file").content == source
        denied_upload = reader.put(
            f"/api/assets/{IMAGE_ASSET_ID}/original-file",
            files={"file": ("replacement.png", _image_bytes(color="blue"), "image/png")},
        )
        assert denied_upload.status_code == 403

    client.cookies.clear()
    assert client.get(thumbnail_url).status_code == 401
    assert client.get(f"/api/assets/{IMAGE_ASSET_ID}/original-file").status_code == 401


def test_image_preview_metadata_never_reads_image_blob():
    with sqlite3.connect(":memory:") as conn:
        conn.execute(
            """CREATE TABLE asset_original_files (
                   asset_id TEXT, file_name TEXT, content_type TEXT, file_data BLOB)"""
        )
        asset_id = "图片 #1+测试"
        conn.execute(
            "INSERT INTO asset_original_files VALUES (?, ?, ?, ?)",
            (asset_id, "photo.png", "image/png", b"not-read-during-inventory"),
        )

        def authorize(action, table, column, database, source):
            if (
                action == sqlite3.SQLITE_READ
                and table == "asset_original_files"
                and column == "file_data"
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorize)
        assets = [{"asset_id": asset_id}, {"asset_id": "missing"}]
        asset_files.attach_image_previews(conn, assets)
        assert assets[0]["image_preview"] == {
            "filename": "photo.png",
            "thumbnail_url": f"/api/assets/{quote(asset_id, safe='')}/original-file/thumbnail",
        }
        assert assets[1]["image_preview"] is None


def test_original_image_thumbnail_handles_encoded_asset_ids(client, tmp_path):
    asset_id = "图片 #1+测试"
    with db_session(client.app.state.db_path) as conn:
        conn.execute(
            """INSERT INTO room_assets (asset_id, name, asset_type, assigned_room_id)
               SELECT ?, '图片示例', asset_type, assigned_room_id FROM room_assets WHERE asset_id = ?""",
            (asset_id, IMAGE_ASSET_ID),
        )
    source = _image_bytes()
    uploaded = client.put(
        f"/api/assets/{quote(asset_id, safe='')}/original-file",
        files={"file": ("photo.png", source, "image/png")},
    )
    assert uploaded.status_code == 200
    preview = _inventory_asset(client, asset_id)["image_preview"]
    assert preview["thumbnail_url"] == f"/api/assets/{quote(asset_id, safe='')}/original-file/thumbnail"
    assert client.get(preview["thumbnail_url"]).status_code == 200
