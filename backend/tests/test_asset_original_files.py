from __future__ import annotations

import csv
from io import StringIO
from pathlib import PurePosixPath
from zipfile import ZipFile
from io import BytesIO

from spatial_asset_hub.asset_files import api as asset_files_api


def _seeded_asset_ids(client, count: int = 2) -> list[str]:
    response = client.get("/api/assets")
    assert response.status_code == 200
    asset_ids = [asset["asset_id"] for asset in response.json()]
    assert len(asset_ids) >= count
    return asset_ids[:count]


def _upload_original(client, asset_id: str, tmp_path, filename: str, content: bytes):
    source = tmp_path / f"{asset_id.replace('/', '_')}-{filename}"
    source.write_bytes(content)
    with source.open("rb") as file:
        response = client.put(
            f"/api/assets/{asset_id}/original-file",
            files={"file": (filename, file, "text/csv")},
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
