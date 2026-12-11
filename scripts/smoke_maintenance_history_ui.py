#!/usr/bin/env python3
"""通过真实浏览器新增维修记录，重启应用后重新打开并核对历史。"""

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
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-A105-002"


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


def login_if_needed(page, base_url: str, username: str, password: str) -> None:
    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
    page.get_by_label("账号").fill(username)
    page.get_by_label("密码").fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    page.wait_for_url(base_url + "/")


def open_asset_detail(page, base_url: str) -> None:
    page.goto(f"{base_url}/")
    page.get_by_role("button", name="资产借还与到期", exact=True).click()
    search = page.get_by_role("searchbox", name="搜索设备")
    search.fill(ASSET_ID)
    catalog = page.locator(
        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
    )
    row = catalog.locator("tbody tr").filter(has_text=ASSET_ID)
    row.get_by_role("button", name="登记借还", exact=True).click()
    detail = page.locator(".checkout-center .equipment-detail")
    detail.get_by_role("heading", name="维护历史", exact=True).wait_for()


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build。")

    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(exist_ok=True)
    user = "maintenance-history-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {user: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    suffix = secrets.token_hex(3).upper()
    fault = f"浏览器烟测事项 {suffix}：设备开机后无法完成自检"
    resolution = f"浏览器烟测处理 {suffix}：更换电源模块并完成连续运行测试"
    handler = f"烟测处理人 {suffix}"
    repair_date = date.today().isoformat()
    cost = "268.50"
    checks: list[str] = []

    with tempfile.TemporaryDirectory(prefix="maintenance-history-ui-", dir=tmp_root) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "maintenance.sqlite3"),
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
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()
                with running_app(port, env, work_dir / "app-first.log") as base_url:
                    login_if_needed(page, base_url, user, password)
                    open_asset_detail(page, base_url)
                    form = page.locator(".maintenance-history-form")
                    form.get_by_label("维护类型").select_option("replacement")
                    form.get_by_label("维护事项").fill(fault)
                    form.get_by_label("维护日期").fill(repair_date)
                    form.get_by_label("费用（元）").fill(cost)
                    form.get_by_label("处理内容").fill(resolution)
                    form.get_by_label("处理人").fill(handler)
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith(
                            f"/api/assets/{ASSET_ID}/maintenance-history"
                        )
                    ) as response_info:
                        form.get_by_role("button", name="保存维护记录", exact=True).click()
                    if response_info.value.status != 201:
                        raise AssertionError(
                            f"新增维修记录接口返回 HTTP {response_info.value.status}。"
                        )
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text(fault)
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text(resolution)
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text(repair_date)
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text("¥268.50")
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text("更换部件")
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text(handler)

                    filters = page.locator(".maintenance-history-filters")
                    filters.get_by_label("维护类型").select_option("inspection")
                    expect(page.get_by_text("暂无符合条件的维护记录。", exact=True)).to_be_visible()
                    filters.get_by_label("维护类型").select_option("replacement")
                    filters.get_by_label("开始日期").fill(repair_date)
                    filters.get_by_label("结束日期").fill(repair_date)
                    expect(page.locator(".maintenance-history-timeline li")).to_contain_text(handler)
                    checks.append("通过设备详情表单新增更换部件记录，并按日期和类型筛选时间线")

                # running_app 已停止第一个 uvicorn 进程；重用同一数据库、密钥和浏览器会话重新启动。
                with running_app(port, env, work_dir / "app-restarted.log") as base_url:
                    login_if_needed(page, base_url, user, password)
                    open_asset_detail(page, base_url)
                    record = page.locator(".maintenance-history-timeline li").first
                    expect(record).to_contain_text(fault)
                    expect(record).to_contain_text(resolution)
                    expect(record).to_contain_text(repair_date)
                    expect(record).to_contain_text("¥268.50")
                    expect(record).to_contain_text("更换部件")
                    expect(record).to_contain_text(handler)
                    checks.append("停止并重启 FastAPI 后，从设备列表重新打开详情，仍可查看完整维护历史")
                context.close()
            finally:
                browser.close()

    return {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "asset_id": ASSET_ID,
        "checks": checks,
    }


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(
            f"缺少浏览器依赖（{error}），请安装 Playwright Python 包并下载 Chromium。",
            file=sys.stderr,
        )
        raise SystemExit(1) from error
    except Exception as error:
        print(f"设备维修历史真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
