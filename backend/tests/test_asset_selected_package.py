from __future__ import annotations

import json
from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

TRIANGLE_OBJ = b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"


def _assets_by_id(client) -> dict[str, dict]:
    response = client.get("/api/assets")
    assert response.status_code == 200
    return {asset["asset_id"]: asset for asset in response.json()}


def _upload_original(client, asset_id: str, filename: str, content: bytes, mime: str):
    response = client.put(
        f"/api/assets/{asset_id}/original-file",
        files={"file": (filename, content, mime)},
    )
    assert response.status_code == 200, response.text
    return response


def _upload_model(client, asset_id: str, filename: str, content: bytes = TRIANGLE_OBJ):
    response = client.put(
        f"/api/assets/{asset_id}/model",
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    return response


def _read_package(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/zip")
    assert response.headers["content-disposition"].startswith("attachment;")
    archive = ZipFile(BytesIO(response.content))
    manifest = json.loads(archive.read("资产清单.json").decode("utf-8"))
    return archive, manifest


def _asset_archive_dir(asset_id: str) -> str:
    encoded_id = quote(asset_id, safe="-_~").replace(".", "%2E")
    return f"assets/asset-{encoded_id}"


def _create_asset(client, asset_id: str, name: str, asset_type: str):
    response = client.post(
        "/api/assets",
        json={"asset_id": asset_id, "name": name, "asset_type": asset_type},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_selected_package_contains_only_selected_assets_and_original_models(client):
    assets = _assets_by_id(client)
    second_id, first_id, unselected_id = list(assets)[:3]
    original_bytes = b"original-source\x00\xff"
    model_bytes = TRIANGLE_OBJ
    first_bytes = "设备记录,完成\n".encode("utf-8")

    _upload_original(client, second_id, "设备资料.pdf", original_bytes, "application/pdf")
    _upload_model(client, second_id, "三角模型.obj", model_bytes)
    _upload_original(client, first_id, "检测记录.csv", first_bytes, "text/csv; charset=utf-8")
    _upload_original(client, unselected_id, "未选择.txt", b"exclude", "text/plain")

    response = client.post(
        "/api/assets/selected-package",
        json={"asset_ids": [second_id, first_id, second_id]},
    )
    archive, manifest = _read_package(response)
    with archive:
        second_dir = _asset_archive_dir(second_id)
        first_dir = _asset_archive_dir(first_id)
        assert archive.namelist() == [
            f"{second_dir}/原文件/设备资料.pdf",
            f"{second_dir}/关联文件/三角模型.obj",
            f"{first_dir}/原文件/检测记录.csv",
            "资产清单.json",
        ]

        assert manifest["格式版本"] == 1
        assert [asset["资产编号"] for asset in manifest["资产列表"]] == [
            second_id,
            first_id,
        ]
        assert [asset["名称"] for asset in manifest["资产列表"]] == [
            assets[second_id]["name"],
            assets[first_id]["name"],
        ]
        assert [asset["资产类型"] for asset in manifest["资产列表"]] == [
            assets[second_id]["asset_type"],
            assets[first_id]["asset_type"],
        ]
        assert all(asset["资产类型"] for asset in manifest["资产列表"])
        second_files = {
            entry["文件类型"]: entry
            for entry in manifest["资产列表"][0]["文件列表"]
        }
        first_files = manifest["资产列表"][1]["文件列表"]
        assert set(second_files) == {"原文件", "关联模型"}
        assert len(first_files) == 1

        expected_entries = {
            "原文件": ("设备资料.pdf", "application/pdf", original_bytes),
            "关联模型": ("三角模型.obj", "application/octet-stream", model_bytes),
        }
        for kind, (filename, content_type, content) in expected_entries.items():
            entry = second_files[kind]
            assert entry["文件名"] == filename
            assert entry["媒体类型"] == content_type
            assert entry["字节数"] == len(content)
            assert entry["包内相对路径"] == f"{second_dir}/" + (
                f"原文件/{filename}" if kind == "原文件" else f"关联文件/{filename}"
            )
            assert archive.read(entry["包内相对路径"]) == content

        first_entry = first_files[0]
        assert first_entry == {
            "包内相对路径": f"{first_dir}/原文件/检测记录.csv",
            "文件名": "检测记录.csv",
            "文件类型": "原文件",
            "媒体类型": "text/csv; charset=utf-8",
            "字节数": len(first_bytes),
        }
        assert archive.read(first_entry["包内相对路径"]) == first_bytes


def test_selected_package_rejects_missing_assets_and_original_files(client):
    assets = _assets_by_id(client)
    existing_without_original = next(iter(assets))
    missing_asset_id = "EQ-DELIVERY-MISSING-001"

    response = client.post(
        "/api/assets/selected-package",
        json={"asset_ids": [missing_asset_id, existing_without_original]},
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert any(
        item["asset_id"] == missing_asset_id for item in detail["missing_assets"]
    )
    assert any(
        item["asset_id"] == existing_without_original
        and item["file_type"] == "原文件"
        for item in detail["missing_files"]
    )
    assert "message" in detail


def test_selected_package_encodes_asset_id_path_and_includes_asset_type(client):
    asset_id = "CON:alpha.1"
    asset = _create_asset(client, asset_id, "路径设备", "特殊编号仪器")
    original_bytes = b"registered-original"
    _upload_original(client, asset_id, "路径设备.txt", original_bytes, "text/plain")

    response = client.post(
        "/api/assets/selected-package", json={"asset_ids": [asset_id]}
    )
    archive, manifest = _read_package(response)
    with archive:
        expected_path = f"{_asset_archive_dir(asset_id)}/原文件/路径设备.txt"
        manifest_path = manifest["资产列表"][0]["文件列表"][0]["包内相对路径"]
        assert manifest_path == expected_path
        assert archive.namelist() == [manifest_path, "资产清单.json"]
        assert manifest == {
            "格式版本": 1,
            "资产列表": [
                {
                    "资产编号": asset_id,
                    "名称": asset["name"],
                    "资产类型": asset["asset_type"],
                    "文件列表": [
                        {
                            "文件类型": "原文件",
                            "文件名": "路径设备.txt",
                            "包内相对路径": expected_path,
                            "媒体类型": "text/plain",
                            "字节数": len(original_bytes),
                        }
                    ],
                }
            ],
        }
        assert archive.read(manifest_path) == original_bytes


def test_selected_package_blocks_registered_model_without_blob(client, monkeypatch):
    asset_id = "EQ-PACKAGE-MISSING-MODEL-BLOB"

    class QueryResult:
        def fetchall(self):
            return [
                {
                    "asset_id": asset_id,
                    "name": "模型内容缺失设备",
                    "asset_type": "测试仪器",
                    "original_file_name": "source.txt",
                    "original_content_type": "text/plain",
                    "original_file_data": b"original",
                    "model_file_name": "registered.obj",
                    "model_file_data": None,
                }
            ]

    class ConnectionWithMissingModelBlob:
        def execute(self, _query, _parameters):
            return QueryResult()

    package_route = next(
        route
        for route in client.app.routes
        if getattr(route, "path", None) == "/api/assets/selected-package"
    )
    connection_dependency = next(
        dependency.call
        for dependency in package_route.dependant.dependencies
        if dependency.name == "conn"
    )
    monkeypatch.setitem(
        client.app.dependency_overrides,
        connection_dependency,
        lambda: ConnectionWithMissingModelBlob(),
    )

    response = client.post(
        "/api/assets/selected-package", json={"asset_ids": [asset_id]}
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["missing_files"] == [
        {
            "asset_id": asset_id,
            "asset_name": "模型内容缺失设备",
            "file_name": "registered.obj",
            "file_type": "关联模型",
            "error": f"资产“模型内容缺失设备”（{asset_id}）的关联模型缺少文件内容。",
        }
    ]


def test_selected_package_deduplicates_ids_and_keeps_request_order(client):
    assets = _assets_by_id(client)
    asset_ids = list(assets)[:2]
    for asset_id in asset_ids:
        _upload_original(client, asset_id, f"{asset_id}.txt", asset_id.encode(), "text/plain")

    request_ids = [asset_ids[1], asset_ids[0], asset_ids[1]]
    first_response = client.post(
        "/api/assets/selected-package", json={"asset_ids": request_ids}
    )
    second_response = client.post(
        "/api/assets/selected-package", json={"asset_ids": request_ids}
    )
    first_archive, first_manifest = _read_package(first_response)
    second_archive, second_manifest = _read_package(second_response)
    with first_archive, second_archive:
        assert [asset["资产编号"] for asset in first_manifest["资产列表"]] == request_ids[:2]
        assert first_manifest == second_manifest
        assert first_archive.namelist() == second_archive.namelist()


def test_selected_package_rejects_empty_and_unsafe_asset_ids(client):
    empty = client.post("/api/assets/selected-package", json={"asset_ids": []})
    unsafe = client.post(
        "/api/assets/selected-package", json={"asset_ids": ["../outside"]}
    )

    assert empty.status_code == 400
    assert unsafe.status_code == 400


def test_requester_can_download_selected_package_but_cannot_upload_files(
    client, authenticated_client_factory
):
    asset_id = next(iter(_assets_by_id(client)))
    _upload_original(client, asset_id, "shared.txt", b"registered", "text/plain")

    with authenticated_client_factory(
        client.app,
        username="requester.test",
        password="synthetic-requester-pass",
    ) as requester:
        package = requester.post(
            "/api/assets/selected-package", json={"asset_ids": [asset_id]}
        )
        upload = requester.put(
            f"/api/assets/{asset_id}/original-file",
            files={"file": ("replacement.txt", b"replacement", "text/plain")},
        )

    assert package.status_code == 200
    assert upload.status_code == 403
