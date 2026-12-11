#!/usr/bin/env python3
"""用临时数据库和真实浏览器验收设备保修信息的创建、编辑、详情与筛选。"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def running_app(port: int, env: dict[str, str], log_path: Path):
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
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


def run() -> None:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")

    username = "warranty-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {username: {"password": password, "role": "admin"}}
    suffix = secrets.token_hex(3).upper()
    today = date.today()
    assets = {
        "expired": (f"W-SMOKE-{suffix}-OLD", f"保修烟测已过期设备 {suffix}", today - timedelta(days=7)),
        "upcoming": (f"W-SMOKE-{suffix}-DUE", f"保修烟测即将到期设备 {suffix}", today + timedelta(days=14)),
        "active": (f"W-SMOKE-{suffix}-OK", f"保修烟测有效设备 {suffix}", today + timedelta(days=60)),
    }
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    with tempfile.TemporaryDirectory(prefix="asset-warranty-") as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "warranty.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    page.get_by_test_id("asset-warranty-tab").click()
                    expect(page.get_by_role("heading", name="资产保修管理")).to_be_visible()

                    for state, (asset_id, name, expiry) in assets.items():
                        page.get_by_role("button", name="新增资产", exact=True).click()
                        form = page.get_by_test_id("asset-editor-form")
                        form.get_by_label("资产编号").fill(asset_id)
                        form.get_by_label("资产名称").fill(name)
                        form.get_by_label("资产类型").fill("烟测设备")
                        form.get_by_label("保修厂商").fill(f"{state} 烟测厂商")
                        form.get_by_test_id("warranty-start-date-input").fill(
                            (expiry - timedelta(days=365)).isoformat()
                        )
                        form.get_by_test_id("warranty-expiry-date-input").fill(expiry.isoformat())
                        form.get_by_test_id("asset-save-button").click()
                        detail = page.locator(".warranty-detail")
                        expect(detail).to_contain_text(name)
                        expect(detail).to_contain_text(f"{state} 烟测厂商")
                        expect(detail).to_contain_text(expiry.isoformat())

                    upcoming_id, upcoming_name, upcoming_expiry = assets["upcoming"]
                    upcoming_row = page.locator(".warranty-list tbody tr").filter(has_text=upcoming_id)
                    upcoming_row.get_by_role("button", name="编辑", exact=True).click()
                    form = page.get_by_test_id("asset-editor-form")
                    updated_expiry = today + timedelta(days=21)
                    form.get_by_label("保修厂商").fill("烟测编辑后的保修厂商")
                    form.get_by_test_id("warranty-expiry-date-input").fill(updated_expiry.isoformat())
                    form.get_by_test_id("asset-save-button").click()
                    detail = page.locator(".warranty-detail")
                    expect(detail).to_contain_text("烟测编辑后的保修厂商")
                    expect(detail).to_contain_text(updated_expiry.isoformat())

                    status_filter = page.get_by_label("按保修状态筛选")
                    for state, expected_label in (
                        ("expired", "已过期"),
                        ("upcoming", "即将到期"),
                        ("active", "保修有效"),
                    ):
                        status_filter.select_option(state)
                        row = page.locator(".warranty-list tbody tr")
                        expect(row).to_have_count(1)
                        expected_id = assets[state][0]
                        expect(row).to_contain_text(expected_id)
                        expect(row).to_contain_text(expected_label)
                        if state == "upcoming":
                            expect(row).to_contain_text(upcoming_name)
                            expect(row).to_contain_text(updated_expiry.isoformat())
                    print("保修真实浏览器烟测通过：创建、编辑、详情及已过期/即将到期/有效筛选均已核验。")
            finally:
                browser.close()


if __name__ == "__main__":
    try:
        run()
    except ImportError as error:
        print(
            f"缺少浏览器依赖（{error}），请在临时 Python 环境安装 playwright 并安装 Chromium。",
            file=sys.stderr,
        )
        raise SystemExit(1)
    except Exception as error:
        print(f"保修真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1)
