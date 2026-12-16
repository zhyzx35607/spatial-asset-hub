#!/usr/bin/env python3
"""Verify scene-gallery model bundle recovery over the real HTTP API."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from smoke_scene_asset_bundle import (
    MODEL_SAMPLES,
    OTHER_ROOM_CODE,
    ROOM_CODE,
    HttpClient,
    allocate_port,
    error_detail,
    get_inventory,
    get_room,
    login,
    running_app,
    upload_model,
)

ROOT = Path(__file__).resolve().parents[1]
NO_MODEL_ROOM_CODE = "A102"
SELECTED_ASSET_IDS = ("EQ-STK-101-001", "EQ-STK-101-003")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def verify() -> dict[str, object]:
    if any(not sample.is_file() for sample in MODEL_SAMPLES.values()):
        raise RuntimeError("缺少场景模型 ZIP 烟测样例。")

    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_parent.mkdir(parents=True, exist_ok=True)
    checks: list[str] = []

    with tempfile.TemporaryDirectory(
        prefix="scene-asset-bundle-recovery-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        storage_dir = work_dir / "storage"
        storage_dir.mkdir()
        staged_samples: dict[str, Path] = {}
        for room_code, source in MODEL_SAMPLES.items():
            staged = work_dir / f"{room_code}-{source.name}"
            staged.write_bytes(source.read_bytes())
            staged_samples[room_code] = staged

        username = "scene-asset-bundle-recovery-admin"
        password = secrets.token_urlsafe(32)
        env = {
            **os.environ,
            "TMPDIR": str(storage_dir),
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
                {username: {"password": password, "role": "admin"}}
            ),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }

        with running_app(allocate_port(), env, work_dir / "app.log") as base_url:
            client = HttpClient(base_url)
            login(client, username, password)

            room = get_room(client, ROOM_CODE)
            other_room = get_room(client, OTHER_ROOM_CODE)
            no_model_room = get_room(client, NO_MODEL_ROOM_CODE)
            initial_gallery = get_inventory(client, room["id"])
            initial_asset_ids = {
                asset["asset_id"] for asset in initial_gallery["assets"]
            }
            require(
                set(SELECTED_ASSET_IDS).issubset(initial_asset_ids),
                f"场景清单缺少待上传模型的资产：{SELECTED_ASSET_IDS}",
            )
            other_gallery = get_inventory(client, other_room["id"])
            other_asset = next(
                (
                    asset
                    for asset in other_gallery["assets"]
                    if asset.get("asset_id") == "EQ-A105-001"
                ),
                None,
            )
            require(other_asset is not None, "另一房间清单缺少跨房间校验资产。")
            checks.append("通过 HTTP 获取场景画廊清单并确认房间资产")

            upload_model(client, SELECTED_ASSET_IDS[0], staged_samples[ROOM_CODE])
            upload_model(client, SELECTED_ASSET_IDS[1], staged_samples[OTHER_ROOM_CODE])
            gallery = get_inventory(client, room["id"])
            gallery_by_id = {
                asset["asset_id"]: asset for asset in gallery["assets"]
            }
            require(
                all(
                    gallery_by_id.get(asset_id, {}).get("model_preview") is not None
                    for asset_id in SELECTED_ASSET_IDS
                ),
                "画廊清单未为已上传模型的资产返回 model_preview。",
            )
            selected_ids = [
                asset_id
                for asset_id in SELECTED_ASSET_IDS
                if gallery_by_id[asset_id]["model_preview"] is not None
            ]
            checks.append("上传模型后画廊清单通过 model_preview 显示可下载模型")

            endpoint = f"/api/rooms/{room['id']}/model-files/batch-download"
            status, headers, archive_bytes = client.json_request(
                "POST", endpoint, {"asset_ids": selected_ids}
            )
            require(
                status == 200,
                f"批量下载失败，HTTP {status}：{archive_bytes.decode('utf-8', 'replace')}",
            )
            expected_archive_name = f"room-{room['id']}-model-files.zip"
            require(
                headers.get("Content-Type", "").split(";", 1)[0] == "application/zip",
                "批量下载未返回 application/zip。",
            )
            require(
                f"filename*=UTF-8''{expected_archive_name}"
                in headers.get("Content-Disposition", ""),
                "批量下载 ZIP 文件名不正确。",
            )
            with ZipFile(BytesIO(archive_bytes)) as archive:
                names = archive.namelist()
                require(
                    names.count("导出说明.json") == 1,
                    f"ZIP 未包含唯一导出说明：{names}",
                )
                manifest = json.loads(archive.read("导出说明.json"))
                require(manifest.get("room_id") == room["id"], "ZIP 房间编号不匹配。")
                manifest_assets = manifest.get("assets", [])
                manifest_by_id = {
                    item.get("asset_id"): item for item in manifest_assets
                }
                require(
                    set(manifest_by_id) == set(selected_ids),
                    f"ZIP 清单与所选资产不一致：{manifest_assets}",
                )
                require(
                    len(names) == len(selected_ids) + 1,
                    f"ZIP 含所选资产以外的成员：{names}",
                )
                for asset_id, sample_key in zip(
                    selected_ids, (ROOM_CODE, OTHER_ROOM_CODE), strict=True
                ):
                    item = manifest_by_id[asset_id]
                    member = item.get("archive_filename")
                    sample = staged_samples[sample_key]
                    require(item.get("status") == "已导出", f"模型未标记为已导出：{item}")
                    require(member in names, f"ZIP 缺少模型成员：{member}")
                    require(
                        str(member).endswith(sample.name),
                        f"ZIP 模型成员未保留原文件名：{member}",
                    )
                    require(
                        archive.read(member) == sample.read_bytes(),
                        f"ZIP 中 {asset_id} 的原始模型字节不匹配。",
                    )
            checks.append("ZIP 成员、清单选择范围及模型原始字节均匹配")

            empty_status, _, empty_body = client.json_request(
                "POST", endpoint, {"asset_ids": []}
            )
            require(
                empty_status == 400
                and error_detail(empty_body) == "请至少选择一项资产。",
                f"空选择错误不正确：HTTP {empty_status} {error_detail(empty_body)}",
            )

            no_model_gallery = get_inventory(client, no_model_room["id"])
            no_model_asset = next(
                (
                    asset
                    for asset in no_model_gallery["assets"]
                    if asset.get("model_preview") is None
                ),
                None,
            )
            require(no_model_asset is not None, "无模型房间没有无模型资产。")
            no_model_status, _, no_model_body = client.json_request(
                "POST",
                f"/api/rooms/{no_model_room['id']}/model-files/batch-download",
                {"asset_ids": [no_model_asset["asset_id"]]},
            )
            require(
                no_model_status == 404
                and error_detail(no_model_body)
                == "所选资产没有可下载的模型原文件。",
                "无模型资产错误提示不正确："
                f"HTTP {no_model_status} {error_detail(no_model_body)}",
            )

            cross_room_status, _, cross_room_body = client.json_request(
                "POST",
                endpoint,
                {"asset_ids": [selected_ids[0], other_asset["asset_id"]]},
            )
            require(
                cross_room_status == 400
                and error_detail(cross_room_body)
                == "所选资产不存在或当前未关联到该房间。",
                "跨房间资产错误提示不正确："
                f"HTTP {cross_room_status} {error_detail(cross_room_body)}",
            )
            checks.append("空选择、无模型和跨房间请求均返回明确中文错误")

    return {
        "status": "passed",
        "checks": checks,
        "download_filename": expected_archive_name,
        "downloaded_asset_ids": selected_ids,
    }


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
