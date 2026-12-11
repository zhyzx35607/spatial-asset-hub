#!/usr/bin/env python3
"""用真实浏览器页面验证设备借出、状态筛选、归还和历史记录。"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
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


def verify(output_dir: Path, asset_id: str) -> dict:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")

    output_dir.mkdir(parents=True, exist_ok=True)
    (ROOT / ".tmp").mkdir(exist_ok=True)
    demo_password = secrets.token_urlsafe(32)
    users = {"ui-smoke-admin": {"password": demo_password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    with tempfile.TemporaryDirectory(prefix="asset-checkout-ui-", dir=ROOT / ".tmp") as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "demo.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }
        checks: list[str] = []
        api_responses: list[dict[str, str | int]] = []
        screenshots = [
            "01-checkout-registered.png",
            "02-checked-out-filter.png",
            "03-returned-history.png",
        ]
        with sync_playwright() as playwright:
            executable_path = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            browser = playwright.chromium.launch(executable_path=executable_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()

                def record_equipment_response(response) -> None:
                    path = urlsplit(response.url).path
                    if path.startswith("/api/equipment-checkout/"):
                        api_responses.append(
                            {
                                "method": response.request.method,
                                "path": path,
                                "status": response.status,
                            }
                        )

                page.on("response", record_equipment_response)
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill("ui-smoke-admin")
                    page.get_by_label("密码").fill(demo_password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    session_user = page.evaluate(
                        "async () => await (await fetch('/auth/me')).json()"
                    )
                    if session_user != {"username": "ui-smoke-admin", "role": "admin"}:
                        raise AssertionError(f"登录会话身份异常：{session_user}")
                    page.get_by_role("button", name="资产借还与到期", exact=True).click()
                    expect(page.get_by_role("heading", name="资产借还看板")).to_be_visible()

                    page.get_by_label("搜索设备").fill(asset_id)
                    register_button = page.get_by_role("button", name="登记借还", exact=True)
                    expect(register_button).to_have_count(1)
                    register_button.click()
                    detail = page.locator(".checkout-detail-row")
                    expect(detail).to_be_visible()

                    borrower = "页面验证借用人"
                    handoff_note = "页面登记借出备注"
                    return_note = "页面登记归还备注"
                    # Keep the loan outside the seven-day "upcoming" window so the
                    # catalog's "checked out" filter includes it during this check.
                    due_date = (date.today() + timedelta(days=30)).isoformat()
                    detail.get_by_label("借用人").fill(borrower)
                    detail.get_by_label("预计归还日").fill(due_date)
                    detail.get_by_label("借出备注").fill(handoff_note)
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and urlsplit(response.url).path
                        == f"/api/equipment-checkout/assets/{asset_id}/checkout"
                    ) as checkout_response_info:
                        detail.get_by_role("button", name="登记借出", exact=True).click()
                    if checkout_response_info.value.status != 201:
                        raise AssertionError(
                            f"借出接口返回 HTTP {checkout_response_info.value.status}。"
                        )
                    checkout_result = checkout_response_info.value.json()
                    if checkout_result.get("handled_by") != session_user["username"]:
                        raise AssertionError(
                            "借出经办人应取自当前登录会话，"
                            f"实际为 {checkout_result.get('handled_by')!r}。"
                        )
                    expect(detail).to_contain_text(f"当前借用：{borrower}")
                    expect(detail).to_contain_text(f"经办人：{session_user['username']}")
                    expect(detail).to_contain_text(due_date)
                    expect(detail).to_contain_text(handoff_note)
                    page.screenshot(path=str(output_dir / screenshots[0]), full_page=True)
                    checks.append("页面登记借出，并显示当前借用人、预计归还日和借出备注")

                    filters = page.get_by_role("group", name="按设备借用状态筛选")
                    filters.get_by_role("button", name="借出中", exact=True).click()
                    catalog = page.locator(
                        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
                    )
                    asset_row = catalog.locator("tbody tr").filter(has_text=asset_id)
                    expect(asset_row).to_be_visible()
                    expect(asset_row).to_contain_text("借出中")
                    expect(asset_row).to_contain_text(borrower)
                    page.screenshot(path=str(output_dir / screenshots[1]), full_page=True)
                    checks.append("页面按“借出中”筛选后显示该设备和当前借用人")

                    filters.get_by_role("button", name="全部设备", exact=True).click()
                    detail.get_by_label("归还备注").fill(return_note)
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and urlsplit(response.url).path.endswith("/return")
                    ) as return_response_info:
                        detail.get_by_role("button", name="登记归还", exact=True).click()
                    if return_response_info.value.status != 200:
                        raise AssertionError(
                            f"归还接口返回 HTTP {return_response_info.value.status}。"
                        )
                    if not return_response_info.value.json().get("returned_at"):
                        raise AssertionError("归还接口成功响应中没有实际归还时间。")
                    return_result = return_response_info.value.json()
                    if return_result.get("return_handled_by") != session_user["username"]:
                        raise AssertionError(
                            "归还经办人应取自当前登录会话，"
                            f"实际为 {return_result.get('return_handled_by')!r}。"
                        )
                    expect(detail).to_contain_text("当前没有未归还借用记录")
                    expect(detail.get_by_role("heading", name="历史借用记录")).to_be_visible()
                    expect(detail).to_contain_text("已归还")
                    expect(detail).to_contain_text(borrower)
                    expect(detail).to_contain_text(session_user["username"])
                    expect(detail).to_contain_text(return_note)

                    page.get_by_label("按状态筛选借用记录").select_option("returned")
                    history_row = page.locator(".checkout-center table.checkout-table").first.locator("tbody tr").filter(has_text=asset_id)
                    expect(history_row).to_be_visible()
                    expect(history_row).to_contain_text("已归还")
                    filters.get_by_role("button", name="可借用", exact=True).click()
                    catalog = page.locator(
                        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
                    )
                    expect(catalog.locator("tbody tr").filter(has_text=asset_id)).to_contain_text("可借用")
                    page.screenshot(path=str(output_dir / screenshots[2]), full_page=True)
                    checks.append("页面登记归还后清除当前借用，历史记录保留借用人、会话归还经办人和备注")
                    checks.append("页面“已归还”历史筛选可查到记录，设备状态恢复为“可借用”")
                context.close()
            finally:
                browser.close()

        result = {
            "verified_at": datetime.now(UTC).isoformat(),
            "application": "FastAPI with production-built Vue frontend",
            "asset_id": asset_id,
            "checks": checks,
            "api_responses": api_responses,
            "screenshots": screenshots,
        }
        (output_dir / "verification.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-id", default="EQ-A105-002", help="用于隔离数据库 UI 验证的演示资产编号")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "artifacts/asset-loans-ui")
    args = parser.parse_args()
    result = verify(args.output_dir, args.asset_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
