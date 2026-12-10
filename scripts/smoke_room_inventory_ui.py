#!/usr/bin/env python3
"""用真实浏览器验证房间设备清单、借用与维护状态和资产详情。"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
LOAN_ASSET_ID = "EQ-STK-101-002"
MAINTENANCE_ASSET_ID = "EQ-STK-101-004"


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
                    raise RuntimeError(f"应用启动失败：{log_path.read_text(encoding='utf-8')[-3000:]}")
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
    users = {"room-inventory-smoke-admin": {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    api_responses: list[dict[str, str | int]] = []
    screenshots = [
        "01-room-inventory-all.png",
        "02-room-inventory-checked-out.png",
        "03-room-inventory-maintenance.png",
        "04-room-inventory-asset-detail.png",
    ]
    with tempfile.TemporaryDirectory(prefix="room-inventory-ui-", dir=ROOT / ".tmp") as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "demo.sqlite3"),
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
                        api_responses.append(
                            {
                                "method": response.request.method,
                                "path": path,
                                "filter": parse_qs(parsed_url.query).get("status", ["all"])[0],
                                "status": response.status,
                            }
                        )

                page.on("response", record_inventory_response)
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill("room-inventory-smoke-admin")
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    page.get_by_role("tablist", name="楼层切换").get_by_role(
                        "button", name="1F", exact=True
                    ).click()
                    room_node = page.locator(f'.room-node[data-room-code="{ROOM_CODE}"]')
                    try:
                        room_node.click(timeout=10_000)
                    except Exception as exc:
                        page.screenshot(path=str(output_dir / "failed-home.png"), full_page=True)
                        home_text = page.locator("body").inner_text()[:2000]
                        raise RuntimeError(
                            f"切换到 1F 后未能打开房间 {ROOM_CODE}。页面内容：{home_text}"
                        ) from exc
                    drawer = page.locator('.drawer-panel[role="dialog"]')
                    expect(drawer).to_contain_text(ROOM_CODE)
                    drawer.get_by_test_id("open-room-assets").click()
                    expect(page.get_by_role("heading", name="房间设备清单")).to_be_visible()
                    expect(page.locator(".selected-room-line")).to_contain_text(ROOM_CODE)

                    inventory = page.locator(".room-assets-page")
                    expect(inventory.locator(".summary-grid")).to_contain_text("5")
                    all_rows = inventory.locator(".asset-table tbody tr")
                    for suffix in range(1, 6):
                        expect(all_rows.filter(has_text=f"EQ-STK-101-{suffix:03d}")).to_be_visible()
                    expect(api_responses[-1]["status"]).to_be(200)
                    expect(api_responses[-1]["filter"]).to_be("all")
                    page.screenshot(path=str(output_dir / screenshots[0]), full_page=True)
                    checks.append("切换到 1F 后打开 STK-101 房间抽屉及清单，并显示五件示例设备")

                    filters = inventory.get_by_role("group", name="按设备状态筛选")
                    filters.get_by_role("button", name="借用中", exact=True).click()
                    loan_row = inventory.locator(".asset-table tbody tr").filter(has_text=LOAN_ASSET_ID)
                    expect(loan_row).to_be_visible()
                    expect(loan_row).to_contain_text("示例巡检组")
                    expect(loan_row).to_contain_text("即将到期")
                    if not re.search(r"应还：\d{4}-\d{2}-\d{2}", loan_row.inner_text()):
                        raise AssertionError("借用设备没有显示有效的应还日期。")
                    expect(inventory.locator(".asset-table tbody tr")).to_have_count(1)
                    expect(api_responses[-1]["status"]).to_be(200)
                    expect(api_responses[-1]["filter"]).to_be("checked_out")
                    page.screenshot(path=str(output_dir / screenshots[1]), full_page=True)
                    checks.append("按“借用中”筛选后显示借用人、即将到期状态和应还日期")

                    filters.get_by_role("button", name="待维护", exact=True).click()
                    maintenance_row = inventory.locator(".asset-table tbody tr").filter(
                        has_text=MAINTENANCE_ASSET_ID
                    )
                    expect(maintenance_row).to_be_visible()
                    expect(maintenance_row).to_contain_text("待处理")
                    expect(maintenance_row).to_contain_text("未借出")
                    expect(inventory.locator(".asset-table tbody tr")).to_have_count(1)
                    expect(api_responses[-1]["status"]).to_be(200)
                    expect(api_responses[-1]["filter"]).to_be("maintenance")
                    page.screenshot(path=str(output_dir / screenshots[2]), full_page=True)
                    checks.append("按“待维护”筛选后显示设备待处理状态")

                    with context.expect_page() as detail_info:
                        maintenance_row.get_by_role("link", name="打开详情").click()
                    detail_page = detail_info.value
                    expect(detail_page).to_have_url(f"{base_url}/assets/{MAINTENANCE_ASSET_ID}")
                    expect(detail_page.get_by_role("heading", name="网络分析仪", exact=True)).to_be_visible()
                    expect(detail_page.locator(".repair-record")).to_contain_text(
                        "MO-STK-101-004-DEMO"
                    )
                    expect(detail_page.locator(".repair-record")).to_contain_text(
                        "网络分析仪端口需要清洁并复测"
                    )
                    expect(detail_page.locator(".repair-record")).to_contain_text("园区维修组")
                    detail_page.screenshot(path=str(output_dir / screenshots[3]), full_page=True)
                    checks.append("从待维护设备行打开资产详情，并核对工单编号、描述和处理人")
                    detail_page.close()
                context.close()
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "room_code": ROOM_CODE,
        "checks": checks,
        "api_responses": api_responses,
        "screenshots": screenshots,
    }
    (output_dir / "verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / ".tmp/room-inventory-smoke")
    args = parser.parse_args()
    result = verify(args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
