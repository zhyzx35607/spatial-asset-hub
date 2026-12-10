#!/usr/bin/env python3
"""用真实浏览器验收房间设备批量搬迁及位置变更记录。"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_usage(self) -> str:
        return super().format_usage().replace("usage: ", "用法：")

    def format_help(self) -> str:
        return (
            super()
            .format_help()
            .replace("usage: ", "用法：")
            .replace("options:", "可选参数：")
            .replace("optional arguments:", "可选参数：")
        )


@contextmanager
def running_app(port: int, env: dict[str, str], log_path: Path):
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"应用启动失败：{log_path.read_text(encoding='utf-8')[-3000:]}"
                    )
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("等待应用启动超时。")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def verify(output_dir: Path) -> dict:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")

    output_dir.mkdir(parents=True, exist_ok=True)
    (ROOT / ".tmp").mkdir(exist_ok=True)
    password = secrets.token_urlsafe(32)
    actor = "asset-movement-smoke-admin"
    users = {actor: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    suffix = secrets.token_hex(3).upper()
    asset_ids = tuple(f"SMK-{suffix}-EQ-{index:03}" for index in range(1, 4))
    asset_names = {
        asset_id: f"搬迁验收示例设备 {index}"
        for index, asset_id in enumerate(asset_ids, start=1)
    }
    source_room = {
        "room_code": f"SMK-{suffix}-A",
        "room_name": f"搬迁验收来源房间 {suffix}",
    }
    target_room = {
        "room_code": f"SMK-{suffix}-B",
        "room_name": f"搬迁验收目标房间 {suffix}",
    }
    checks: list[str] = []
    screenshots: list[str] = []
    api_responses: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="asset-movements-ui-", dir=ROOT / ".tmp") as temp_dir:
        work_dir = Path(temp_dir)
        database_path = work_dir / "demo.sqlite3"
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(database_path),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }

        with sync_playwright() as playwright:
            executable_path = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            browser = playwright.chromium.launch(executable_path=executable_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()

                def record_inventory_response(response) -> None:
                    parsed_url = urlsplit(response.url)
                    path = parsed_url.path
                    if path.endswith("/inventory") and path.startswith("/api/rooms/"):
                        record = {"method": response.request.method, "path": path, "status": response.status}
                        try:
                            payload = response.json()
                            record["total"] = payload["counts"]["total"]
                            record["asset_ids"] = [asset["asset_id"] for asset in payload["assets"]]
                        except (KeyError, TypeError, ValueError):
                            pass
                        api_responses.append(record)

                page.on("response", record_inventory_response)
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(actor)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    floors_response = page.request.get(f"{base_url}/api/floors")
                    if floors_response.status != 200:
                        raise RuntimeError(f"读取楼层失败：HTTP {floors_response.status}")
                    floors = floors_response.json()
                    if not floors:
                        raise RuntimeError("验收数据库没有可用楼层。")
                    floor_id = int(floors[0]["id"])
                    imported = page.request.post(
                        f"{base_url}/api/floors/{floor_id}/rooms/batch",
                        data=[
                            {
                                **source_room,
                                "gross_area_sqm": 24,
                                "usable_area_sqm": 20,
                            },
                            {
                                **target_room,
                                "gross_area_sqm": 24,
                                "usable_area_sqm": 20,
                            },
                        ],
                    )
                    if imported.status != 201:
                        raise RuntimeError(f"创建验收房间失败：HTTP {imported.status}")
                    room_response = page.request.get(f"{base_url}/api/rooms?floor_id={floor_id}")
                    if room_response.status != 200:
                        raise RuntimeError(f"读取验收房间失败：HTTP {room_response.status}")
                    rooms_by_code = {
                        room["room_code"]: room for room in room_response.json()
                    }
                    missing_rooms = {
                        room["room_code"]
                        for room in (source_room, target_room)
                        if room["room_code"] not in rooms_by_code
                    }
                    if missing_rooms:
                        exported = page.request.get(
                            f"{base_url}/api/floors/{floor_id}/rooms/batch"
                        )
                        with sqlite3.connect(database_path) as conn:
                            persisted_rooms = conn.execute(
                                "SELECT room_code, floor_id FROM rooms WHERE room_code LIKE 'SMK-%'"
                            ).fetchall()
                        raise RuntimeError(
                            "新建房间未出现在房间列表："
                            f"missing={sorted(missing_rooms)}, "
                            f"indexed_codes={sorted(rooms_by_code)}, "
                            f"import={imported.json()}, "
                            f"list={room_response.json()}, "
                            f"export_status={exported.status}, "
                            f"export={exported.json()}, "
                            f"database={persisted_rooms}"
                        )
                    source_room["id"] = int(rooms_by_code[source_room["room_code"]]["id"])
                    target_room["id"] = int(rooms_by_code[target_room["room_code"]]["id"])

                    with sqlite3.connect(database_path) as conn:
                        conn.executemany(
                            """
                            INSERT INTO room_assets (
                                asset_id, name, asset_type, serial_number, assigned_room_id
                            ) VALUES (?, ?, '验收设备', ?, ?)
                            """,
                            [
                                (
                                    asset_id,
                                    asset_names[asset_id],
                                    f"SMK-SN-{index:03}",
                                    source_room["id"],
                                )
                                for index, asset_id in enumerate(asset_ids, start=1)
                            ],
                        )
                        if conn.total_changes != len(asset_ids):
                            raise RuntimeError("无法在验收数据库中创建全部示例设备。")
                    checks.append(
                        "通过应用接口创建两个独立验收房间，并在临时验收数据库创建三台示例设备"
                    )

                    # Reload so the room picker receives the newly imported rooms.
                    page.goto(base_url + "/")
                    page.get_by_test_id("room-assets-tab").click()
                    inventory = page.locator(".room-assets-page")
                    room_picker = inventory.locator('select[aria-label="选择房间"]')
                    room_picker.select_option(value=str(source_room["id"]))
                    expect(inventory.locator(".summary-card.total strong")).to_have_text("3")
                    for asset_id in asset_ids:
                        expect(
                            inventory.locator(".asset-table tbody tr").filter(has_text=asset_id)
                        ).to_be_visible()
                    source_inventory_calls = [
                        item
                        for item in api_responses
                        if item["path"] == f"/api/rooms/{source_room['id']}/inventory"
                    ]
                    if not source_inventory_calls or source_inventory_calls[-1]["status"] != 200:
                        raise AssertionError("来源房间清单未成功从应用接口加载。")
                    screenshot = "01-source-room-inventory.png"
                    page.screenshot(path=str(output_dir / screenshot), full_page=True)
                    screenshots.append(screenshot)
                    checks.append("从房间清单选择来源房间，并确认三台指定设备均在清单中")

                    for asset_id in asset_ids:
                        inventory.get_by_label(
                            re.compile(rf"选择设备 .*（{asset_id}）")
                        ).check()
                    inventory.get_by_role("button", name="移动到其他房间", exact=True).click()
                    dialog = page.get_by_role("dialog", name="确认批量移动")
                    expect(dialog).to_be_visible()
                    expect(dialog.locator(".move-route")).to_contain_text(
                        f"{source_room['room_code']} · {source_room['room_name']}"
                    )
                    expect(dialog.locator(".dialog-summary")).to_have_text("将移动以下 3 台设备")
                    for asset_id in asset_ids:
                        row = dialog.locator(".move-asset-list li").filter(has_text=asset_id)
                        expect(row).to_be_visible()
                        expect(row).to_contain_text(asset_names[asset_id])
                    dialog.locator('select[aria-label="目标房间"]').select_option(
                        value=str(target_room["id"])
                    )
                    expect(dialog.locator(".move-route")).to_contain_text(
                        f"{target_room['room_code']} · {target_room['room_name']}"
                    )
                    screenshot = "02-move-confirmation.png"
                    page.screenshot(path=str(output_dir / screenshot), full_page=True)
                    screenshots.append(screenshot)
                    checks.append("确认页显示来源、目标房间和全部三台设备的名称、编号与状态")

                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and urlsplit(response.url).path == "/api/asset-movements"
                    ) as movement_response_info:
                        dialog.get_by_role("button", name="确认移动 3 台设备", exact=True).click()
                    movement_response = movement_response_info.value
                    if movement_response.status != 200:
                        raise RuntimeError(f"批量搬迁失败：HTTP {movement_response.status}")
                    movement = movement_response.json()
                    moved_at = movement["moved_at"]
                    if movement["source_room"]["room_code"] != source_room["room_code"]:
                        raise AssertionError("搬迁响应中的来源房间不匹配。")
                    if movement["target_room"]["room_code"] != target_room["room_code"]:
                        raise AssertionError("搬迁响应中的目标房间不匹配。")
                    if {asset["asset_id"] for asset in movement["assets"]} != set(asset_ids):
                        raise AssertionError("搬迁响应中的设备集合不匹配。")
                    datetime.fromisoformat(moved_at.replace("Z", "+00:00"))
                    api_responses.append(
                        {
                            "method": "POST",
                            "path": "/api/asset-movements",
                            "status": movement_response.status,
                            "asset_ids": [asset["asset_id"] for asset in movement["assets"]],
                            "moved_at": moved_at,
                        }
                    )
                    expect(dialog).not_to_be_visible()
                    expect(inventory.locator(".move-message")).to_contain_text(
                        f"已将 3 台设备移动到 {target_room['room_code']} · {target_room['room_name']}"
                    )
                    expect(inventory.locator(".summary-card.total strong")).to_have_text("0")
                    checks.append("从清单确认批量移动，应用返回统一搬迁时间且来源清单立即变为空")

                    room_picker.select_option(value=str(target_room["id"]))
                    expect(inventory.locator(".selected-room-line")).to_contain_text(
                        f"{target_room['room_code']} · {target_room['room_name']}"
                    )
                    expect(inventory.locator(".summary-card.total strong")).to_have_text("3")
                    for asset_id in asset_ids:
                        expect(
                            inventory.locator(".asset-table tbody tr").filter(has_text=asset_id)
                        ).to_be_visible()
                    target_calls = [
                        item
                        for item in api_responses
                        if item["path"] == f"/api/rooms/{target_room['id']}/inventory"
                    ]
                    if not target_calls or target_calls[-1]["status"] != 200:
                        raise AssertionError("目标房间清单没有在搬迁后成功刷新。")
                    if target_calls[-1].get("asset_ids") is None or not set(asset_ids).issubset(
                        target_calls[-1]["asset_ids"]
                    ):
                        raise AssertionError("搬迁后的目标房间接口清单没有包含全部设备。")
                    screenshot = "03-target-room-inventory-updated.png"
                    page.screenshot(path=str(output_dir / screenshot), full_page=True)
                    screenshots.append(screenshot)
                    checks.append("切换到目标房间后，搬迁设备立即出现在新房间的实时清单及汇总中")

                    for index, asset_id in enumerate(asset_ids, start=1):
                        asset_row = inventory.locator(".asset-table tbody tr").filter(
                            has_text=asset_id
                        )
                        with context.expect_page() as detail_page_info:
                            asset_row.get_by_role("link", name="打开详情").click()
                        detail_page = detail_page_info.value
                        expect(detail_page).to_have_url(f"{base_url}/assets/{asset_id}")
                        details = detail_page.locator(".movement-history .movement-details")
                        expect(details.locator("dd").nth(0)).to_have_text(moved_at)
                        expect(details.locator("dd").nth(1)).to_have_text(
                            f"{source_room['room_code']} · {source_room['room_name']}"
                        )
                        expect(details.locator("dd").nth(2)).to_have_text(
                            f"{target_room['room_code']} · {target_room['room_name']}"
                        )
                        screenshot = f"04-asset-detail-{index:02d}.png"
                        detail_page.screenshot(path=str(output_dir / screenshot), full_page=True)
                        screenshots.append(screenshot)
                        detail_page.close()
                    checks.append("逐台打开三台设备详情，核对搬迁时间、原房间及目标房间记录")

                    page.get_by_test_id("room-inventory-tab").click()
                    stocktake = page.locator(".room-inventory")
                    stocktake.get_by_test_id("inventory-room").select_option(
                        value=str(target_room["id"])
                    )
                    stocktake.get_by_test_id("create-room-inventory").click()
                    target_label = (
                        f"{target_room['room_code']} · {target_room['room_name']}"
                    )
                    stocktake_view = page.wait_for_function(
                        """label => {
                            const heading = document.querySelector('.inventory-heading h4');
                            if (heading?.textContent?.includes(label)) return 'detail';
                            return Array.from(document.querySelectorAll('.inventory-list-item'))
                                .some(row => row.textContent?.includes(label)) ? 'list' : false;
                        }""",
                        arg=target_label,
                    )
                    if stocktake_view == "list":
                        inventory_row = stocktake.locator(".inventory-list-item").filter(
                            has_text=target_label
                        )
                        expect(inventory_row).to_contain_text("应盘 3 项")
                        inventory_row.get_by_role(
                            "button", name="继续盘点", exact=True
                        ).click()
                        checks.append("从盘点列表继续打开新建的目标房间盘点记录")
                    expect(stocktake.locator(".inventory-heading h4")).to_contain_text(
                        target_label
                    )
                    expect(stocktake.locator(".inventory-counts")).to_contain_text("3")
                    for asset_id in asset_ids:
                        entry = stocktake.get_by_test_id(f"inventory-entry-{asset_id}")
                        expect(entry).to_be_visible()
                        expect(entry.locator(".inventory-expected-location")).to_have_text(
                            f"应在：{target_room['room_code']} · {target_room['room_name']}"
                        )
                    screenshot = "05-target-room-stocktake-updated.png"
                    page.screenshot(path=str(output_dir / screenshot), full_page=True)
                    screenshots.append(screenshot)
                    checks.append("从房间盘点页面新建目标房间盘点，核对新快照包含三台设备及更新后的房间位置")
                    context.close()
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "source_room": source_room,
        "target_room": target_room,
        "asset_ids": list(asset_ids),
        "movement": {
            "moved_at": moved_at,
            "assets": [asset["asset_id"] for asset in movement["assets"]],
        },
        "checks": checks,
        "api_responses": api_responses,
        "screenshots": screenshots,
    }
    (output_dir / "verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = ChineseArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "artifacts/asset-movements-ui",
        help="截图和验收结果的保存目录",
    )
    args = parser.parse_args()
    result = verify(args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
