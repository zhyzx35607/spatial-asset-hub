from __future__ import annotations

import csv
from io import BytesIO, StringIO
from zipfile import ZipFile


def test_handoff_pack_exports_original_and_model_with_manifest(client, tmp_path):
    assets = client.get("/api/assets").json()
    assert len(assets) >= 2
    asset_id = assets[0]["asset_id"]
    missing_files_id = assets[1]["asset_id"]
    asset_details = client.get(f"/api/assets/{asset_id}").json()

    original_bytes = b"handoff-original\x00\xff"
    original_name = "设备.obj"
    original = tmp_path / original_name
    original.write_bytes(original_bytes)
    with original.open("rb") as file:
        uploaded = client.put(
            f"/api/assets/{asset_id}/original-file",
            files={"file": (original_name, file, "application/octet-stream")},
        )
    assert uploaded.status_code == 200, uploaded.text

    model_bytes = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    uploaded_model = client.put(
        f"/api/assets/{asset_id}/model",
        files={"file": (original_name, model_bytes, "application/octet-stream")},
    )
    assert uploaded_model.status_code == 200, uploaded_model.text

    nonexistent_id = "EQ-HANDOFF-MISSING-001"
    response = client.post(
        "/api/assets/handoff-pack",
        json={"asset_ids": [asset_id, missing_files_id, nonexistent_id]},
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Exported-Count"] == "2"
    assert response.headers["X-Missing-Count"] == "4"
    assert response.headers["X-Missing-Asset-Ids"].split(",") == [
        missing_files_id,
        nonexistent_id,
    ]
    with ZipFile(BytesIO(response.content)) as archive:
        members = archive.namelist()
        assert members.count("清单.csv") == 1

        manifest = archive.read("清单.csv").decode("utf-8-sig")
        rows = list(csv.DictReader(StringIO(manifest)))
        rows_by_file = {
            (row["资产编号"], row["文件类别"]): row
            for row in rows
        }
        expected_rows = {
            (requested_asset_id, category)
            for requested_asset_id in (asset_id, missing_files_id, nonexistent_id)
            for category in ("原文件", "三维模型")
        }
        assert set(rows_by_file) == expected_rows
        assert len(rows) == len(rows_by_file) == 6

        original_row = rows_by_file[(asset_id, "原文件")]
        model_row = rows_by_file[(asset_id, "三维模型")]
        for row in (original_row, model_row):
            assert row["资产名称"] == asset_details["name"]
            assert row["资产类型"] == asset_details["asset_type"]
            assert row["序列号"] == asset_details["serial_number"]
            assert row["状态"] == "已归档"

        assert original_row["原文件名"] == original_name
        assert original_row["文件媒体类型/格式"] == "application/octet-stream"
        assert model_row["原文件名"] == original_name
        assert model_row["文件媒体类型/格式"] == "OBJ"
        original_path = original_row["归档相对路径"]
        model_path = model_row["归档相对路径"]
        assert original_path.startswith("资源/")
        assert model_path.startswith("资源/")
        assert original_path != model_path
        assert len(members) == len(set(members))
        assert original_path in members
        assert model_path in members
        assert archive.read(original_path) == original_bytes
        assert archive.read(model_path) == model_bytes
        for category, expected_status in (
            ("原文件", "原文件未上传"),
            ("三维模型", "三维模型未上传"),
        ):
            missing_row = rows_by_file[(missing_files_id, category)]
            assert missing_row["归档相对路径"] == ""
            assert missing_row["状态"] == expected_status

            nonexistent_row = rows_by_file[(nonexistent_id, category)]
            assert nonexistent_row["归档相对路径"] == ""
            assert nonexistent_row["状态"] == "资产不存在，无法归档"

    assert client.get(f"/api/assets/{asset_id}/original-file").content == original_bytes
    assert client.get(uploaded_model.json()["download_url"]).content == model_bytes


def test_handoff_pack_rejects_empty_selection_in_chinese(client):
    response = client.post("/api/assets/handoff-pack", json={"asset_ids": []})

    assert response.status_code == 400
    assert "选择" in response.json()["detail"]
