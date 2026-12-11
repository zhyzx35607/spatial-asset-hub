#!/usr/bin/env python3
"""用真实浏览器验收资产使用说明编辑及二维码详情展示。"""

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
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_MANUAL = "/sample-data/centrifuge-quick-guide.html"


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

    static_root = ROOT / "frontend/dist"
    if not (static_root / "index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")
    if not (static_root / SAMPLE_MANUAL.lstrip("/")).is_file():
        raise RuntimeError(
            f"找不到构建后的本地示例手册 {SAMPLE_MANUAL}，请在 frontend 目录重新运行 npm run build。"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    username = "quick-guide-smoke-admin"
    password = secrets.token_urlsafe(24)
    users = {username: {"password": password, "role": "admin"}}
    suffix = secrets.token_hex(3).upper()
    asset_id = f"QG-SMOKE-{suffix}"
    asset_name = f"说明编辑扫码验收设备 {suffix}"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    manuals = [
        {"title": "离心机快速操作手册（本地示例）", "url": SAMPLE_MANUAL},
        {"title": "待移除手册", "url": "https://example.test/remove-this-manual"},
        {"title": "日常维护检查表", "url": "https://example.test/maintenance-checklist"},
        {"title": "安全注意事项", "url": "https://example.test/safety-notes"},
    ]
    expected_manuals = [manuals[0], manuals[3], manuals[2]]
    instructions = "开机前确认转子已锁紧。\n运行中保持通风，结束后清洁转子槽。"
    api_responses: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="asset-quick-guides-ui-") as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "quick-guides.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_root),
        }

        with sync_playwright() as playwright:
            executable_path = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            browser = playwright.chromium.launch(executable_path=executable_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    page.get_by_test_id("asset-warranty-tab").click()
                    expect(page.get_by_role("heading", name="资产保修管理")).to_be_visible()

                    # Create a disposable test device in the existing asset editor, then use its
                    # existing edit action to verify the requested editing workflow end to end.
                    page.get_by_test_id("new-asset-button").click()
                    form = page.get_by_test_id("asset-editor-form")
                    form.get_by_label("资产编号").fill(asset_id)
                    form.get_by_label("资产名称").fill(asset_name)
                    form.get_by_label("资产类型").fill("离心机")
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and urlsplit(response.url).path == "/api/assets"
                    ) as create_response_info:
                        form.get_by_test_id("asset-save-button").click()
                    create_response = create_response_info.value
                    if create_response.status != 201:
                        raise RuntimeError(f"测试设备创建失败：HTTP {create_response.status}")
                    api_responses.append(
                        {"method": "POST", "path": "/api/assets", "status": create_response.status}
                    )
                    row = page.locator(".warranty-list tbody tr").filter(has_text=asset_id)
                    expect(row).to_be_visible()
                    checks.append("通过现有管理页面创建临时测试设备，供编辑和扫码详情验证")

                    row.get_by_role("button", name="编辑", exact=True).click()
                    form = page.get_by_test_id("asset-editor-form")
                    expect(form.get_by_test_id("quick-guide-instructions")).to_be_visible()
                    expect(form.get_by_test_id("quick-guide-instructions")).to_have_value("")
                    form.get_by_test_id("quick-guide-instructions").fill(instructions)
                    for manual in manuals:
                        form.get_by_test_id("manual-title-input").fill(manual["title"])
                        form.get_by_test_id("manual-url-input").fill(manual["url"])
                        form.get_by_test_id("quick-guide-add-manual").click()
                    manual_list = form.get_by_test_id("quick-guide-manual-list")
                    expect(manual_list.locator("li")).to_have_count(4)
                    form.get_by_test_id("manual-remove-1").click()
                    expect(manual_list).not_to_contain_text("待移除手册")
                    form.get_by_test_id("manual-move-up-2").click()
                    expect(manual_list.locator("li").nth(0)).to_contain_text(
                        "离心机快速操作手册（本地示例）"
                    )
                    expect(manual_list.locator("li").nth(1)).to_contain_text("安全注意事项")
                    expect(manual_list.locator("li").nth(2)).to_contain_text("日常维护检查表")
                    with page.expect_response(
                        lambda response: response.request.method == "PUT"
                        and urlsplit(response.url).path
                        == f"/api/assets/{asset_id}/quick-guide"
                    ) as save_response_info:
                        form.get_by_test_id("asset-save-button").click()
                    save_response = save_response_info.value
                    if save_response.status != 200:
                        raise RuntimeError(f"使用说明保存失败：HTTP {save_response.status}")
                    saved_guide = save_response.json()
                    if saved_guide != {
                        "asset_id": asset_id,
                        "instructions": instructions,
                        "manuals": expected_manuals,
                    }:
                        raise AssertionError("保存接口未返回移除和排序后的说明及手册顺序。")
                    api_responses.append(
                        {
                            "method": "PUT",
                            "path": f"/api/assets/{asset_id}/quick-guide",
                            "status": save_response.status,
                            "manual_titles": [manual["title"] for manual in saved_guide["manuals"]],
                        }
                    )
                    checks.append("在现有资产编辑页保存简要说明，添加手册链接，移除一条并调整剩余手册顺序")

                    row = page.locator(".warranty-list tbody tr").filter(has_text=asset_id)
                    row.get_by_role("button", name="编辑", exact=True).click()
                    form = page.get_by_test_id("asset-editor-form")
                    expect(form.get_by_test_id("quick-guide-instructions")).to_have_value(instructions)
                    persisted_list = form.get_by_test_id("quick-guide-manual-list")
                    expect(persisted_list.locator("li")).to_have_count(3)
                    for index, manual in enumerate(expected_manuals):
                        item = persisted_list.locator("li").nth(index)
                        expect(item).to_contain_text(manual["title"])
                        expect(item).to_contain_text(manual["url"])
                    expect(persisted_list).not_to_contain_text("待移除手册")
                    checks.append("重新打开资产编辑页，确认说明、移除结果和手册排序已持久化")

                    # The QR code points to this existing asset-detail route. Open it in the
                    # authenticated browser and follow the local manual as a real browser link.
                    page.goto(f"{base_url}/assets/{asset_id}")
                    expect(page).to_have_url(f"{base_url}/assets/{asset_id}")
                    expect(page.get_by_role("heading", name="设备使用说明")).to_be_visible()
                    expect(page.locator(".quick-guide-instructions")).to_contain_text(
                        "开机前确认转子已锁紧。"
                    )
                    expect(page.locator(".quick-guide-instructions")).to_contain_text(
                        "运行中保持通风，结束后清洁转子槽。"
                    )
                    qr_manuals = page.locator(".quick-guide-manuals a")
                    expect(qr_manuals).to_have_count(3)
                    for index, manual in enumerate(expected_manuals):
                        link = qr_manuals.nth(index)
                        expect(link).to_have_text(manual["title"])
                        expect(link).to_have_attribute("href", manual["url"])
                    checks.append("打开扫码目标 `/assets/{asset_id}`，确认设备说明与有序的三条手册链接直接显示")

                    with context.expect_page() as manual_page_info:
                        qr_manuals.nth(0).click()
                    manual_page = manual_page_info.value
                    expect(manual_page).to_have_url(base_url + SAMPLE_MANUAL)
                    expect(
                        manual_page.get_by_role(
                            "heading", name="离心机快速操作手册（本地示例）"
                        )
                    ).to_be_visible()
                    expect(manual_page).to_contain_text(
                        "每次使用前确认离心管配平，并检查转子和适配器；运行结束后等待转子完全停止再开盖。"
                    )
                    checks.append("从扫码详情打开本地示例手册，确认真实静态文件内容可读")
                    manual_page.close()
                    context.close()
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "asset_id": asset_id,
        "asset_name": asset_name,
        "instructions": instructions,
        "manuals_in_display_order": expected_manuals,
        "checks": checks,
        "api_responses": api_responses,
    }
    (output_dir / "verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "artifacts/asset-quick-guides-ui",
        help="脱敏验收 JSON 结果的保存目录",
    )
    args = parser.parse_args()
    result = verify(args.output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ImportError as error:
        print(
            f"缺少浏览器依赖（{error}），请在 Python 环境安装 playwright 并安装 Chromium。",
            file=sys.stderr,
        )
        raise SystemExit(1)
    except Exception as error:
        print(f"设备使用说明真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1)
