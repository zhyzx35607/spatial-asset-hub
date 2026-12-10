#!/usr/bin/env python3
"""用隔离数据库中的 STK-101 演示资产验证房间平面图和设备位置 API。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app

ROOM_CODE = "STK-101"
ASSET_IDS = [f"EQ-STK-101-{index:03d}" for index in range(1, 6)]
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\x0bIDAT\x08\xd7c\xf8\x0f\x00\x01\x01\x01\x00"
    b"\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="floorplan-map-smoke-") as temp_dir:
        db_path = Path(temp_dir) / "floorplan-map.db"
        environment = {
            "SPATIAL_HUB_SESSION_SECRET": "floorplan-map-smoke-secret-at-least-32-bytes",
            "SPATIAL_HUB_AUTH_USERS_JSON": (
                '{"smoke-admin":{"password":"smoke-pass-local-only","role":"admin"}}'
            ),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
        }
        with patch.dict(os.environ, environment):
            app = create_app(db_path=db_path, seed=True)
            with TestClient(app) as client:
                login = client.post(
                    "/auth/login",
                    data={"username": "smoke-admin", "password": "smoke-pass-local-only", "next": "/"},
                    follow_redirects=False,
                )
                require(login.status_code == 303, "演示管理员登录失败。")

                rooms = client.get("/api/rooms").json()
                room = next((item for item in rooms if item["room_code"] == ROOM_CODE), None)
                require(room is not None, f"种子数据中找不到 {ROOM_CODE} 房间。")
                catalog = client.get("/api/assets").json()
                assets = {item["asset_id"]: item for item in catalog if item["asset_id"] in ASSET_IDS}
                require(set(assets) == set(ASSET_IDS), "STK-101 种子资产不完整。")
                require(
                    all(item["assigned_room_id"] == room["id"] for item in assets.values()),
                    "STK-101 演示资产的房间归属不符合预期。",
                )

                map_path = f"/api/rooms/{room['id']}/floorplan-map"
                empty = client.get(map_path)
                require(empty.status_code == 200 and empty.json() is None, "新房间应没有已上传平面图。")
                uploaded = client.post(
                    map_path,
                    files={"file": ("stk-101.png", PNG, "image/png")},
                )
                require(uploaded.status_code == 200, f"上传平面图失败：{uploaded.text}")
                require(uploaded.json()["image_replaced"] is False, "首次上传应标记为新增平面图。")

                first = client.post(
                    f"{map_path}/pins",
                    json={"asset_id": ASSET_IDS[0], "x": 0.2, "y": 0.35},
                )
                require(first.status_code == 201, f"新增设备位置失败：{first.text}")
                pin = first.json()
                moved = client.put(
                    f"/api/floorplan-map-pins/{pin['id']}",
                    json={"x": 0.72, "y": 0.64},
                )
                require(moved.status_code == 200, f"移动设备位置失败：{moved.text}")
                require((moved.json()["x"], moved.json()["y"]) == (0.72, 0.64), "移动后的坐标不符。")

                second = client.post(
                    f"{map_path}/pins",
                    json={"asset_id": ASSET_IDS[1], "x": 0.4, "y": 0.5},
                )
                require(second.status_code == 201, f"新增第二个设备位置失败：{second.text}")
                removed = client.delete(f"/api/floorplan-map-pins/{second.json()['id']}")
                require(removed.status_code == 200 and removed.json()["removed"], "移除设备位置失败。")

                replacement = client.post(
                    map_path,
                    files={"file": ("stk-101-revised.png", PNG, "image/png")},
                )
                require(replacement.status_code == 200, f"替换平面图失败：{replacement.text}")
                replaced = replacement.json()
                require(replaced["image_replaced"] is True, "替换上传应标记为已替换。")
                require(replaced["image_name"] == "stk-101-revised.png", "替换后的文件名不符。")
                require(
                    len(replaced["pins"]) == 1 and replaced["pins"][0]["asset_id"] == ASSET_IDS[0],
                    "替换平面图不应丢失保留的设备位置。",
                )
                image = client.get(replaced["image_url"])
                require(image.status_code == 200 and image.content == PNG, "无法读取已保存的平面图图片。")

                search = client.get("/api/assets", params={"q": ASSET_IDS[0]})
                require(search.status_code == 200, "资产搜索请求失败。")
                require([item["asset_id"] for item in search.json()] == [ASSET_IDS[0]], "资产搜索结果不符。")
                detail = client.get(f"/api/assets/{ASSET_IDS[0]}")
                page = client.get(f"/assets/{ASSET_IDS[0]}")
                require(detail.status_code == 200, "现有资产详情 API 路由不可用。")
                require(page.status_code == 200 and assets[ASSET_IDS[0]]["name"] in page.text, "现有资产详情页不可用。")

                cleanup = client.delete(f"/api/floorplan-map-pins/{pin['id']}")
                require(cleanup.status_code == 200, "移除剩余设备位置失败。")
                require(client.get(map_path).json()["pins"] == [], "移除后仍残留设备位置。")

    print(
        f"房间平面图 API 烟测通过：{ROOM_CODE} 使用五件真实种子资产完成上传、替换、"
        "新增、移动、移除、搜索及现有资产详情路由验证。"
    )


if __name__ == "__main__":
    run()
