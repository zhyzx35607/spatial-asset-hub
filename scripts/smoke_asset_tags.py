#!/usr/bin/env python3
"""用真实浏览器验证资产标签维护、房间筛选及重启持久化。"""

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
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
ASSET_IDS = [f"EQ-STK-101-{suffix:03d}" for suffix in range(1, 6)]
TAG_FILTER = "易校准"
SECOND_TAG_FILTER = "需维护"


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
                    details = log_path.read_text(encoding="utf-8")[-3000:]
                    raise RuntimeError(f"FastAPI 启动失败，请检查本地依赖。运行日志：\n{details}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("等待 FastAPI 启动超时。")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def allocate_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def login(page, base_url: str, username: str, password: str) -> None:
    from playwright.sync_api import expect

    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
    page.get_by_label("账号").fill(username)
    page.get_by_label("密码").fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(base_url + "/")


def open_asset_detail(page, context, asset_id: str):
    from playwright.sync_api import expect

    row = page.locator(".room-assets-page .asset-table tbody tr").filter(has_text=asset_id)
    expect(row).to_have_count(1)
    with context.expect_page() as detail_info:
        row.get_by_role("link", name="打开详情").click()
    detail_page = detail_info.value
    detail_page.wait_for_load_state("domcontentloaded")
    expect(detail_page).to_have_url(f"{page.url.rsplit('/', 1)[0]}/assets/{asset_id}")
    return detail_page


def add_tag(detail_page, tag: str) -> None:
    from playwright.sync_api import expect

    detail_page.locator("#asset-tag-input").fill(tag)
    detail_page.get_by_role("button", name="添加标签", exact=True).click()
    expect(detail_page.locator("#asset-tags-status")).to_have_text("标签已保存。")
    expect(detail_page.locator("#asset-tag-list .asset-tag-item").filter(has_text=tag)).to_have_count(1)


def manage_first_asset_tags(detail_page) -> None:
    from playwright.sync_api import expect

    add_tag(detail_page, "烟测临时标签")
    temporary_item = detail_page.locator('.asset-tag-item[data-tag="烟测临时标签"]')
    temporary_item.get_by_role("button", name="编辑", exact=True).click()
    detail_page.locator("#asset-tag-input").fill(TAG_FILTER)
    detail_page.get_by_role("button", name="保存标签", exact=True).click()
    expect(detail_page.locator("#asset-tags-status")).to_have_text("标签已保存。")
    expect(detail_page.locator(f'.asset-tag-item[data-tag="{TAG_FILTER}"]')).to_have_count(1)
    expect(detail_page.locator('.asset-tag-item[data-tag="烟测临时标签"]')).to_have_count(0)

    add_tag(detail_page, "烟测待删除")
    delete_item = detail_page.locator('.asset-tag-item[data-tag="烟测待删除"]')
    delete_item.get_by_role("button", name="删除", exact=True).click()
    expect(detail_page.locator("#asset-tags-status")).to_have_text("标签已保存。")
    expect(detail_page.locator('.asset-tag-item[data-tag="烟测待删除"]')).to_have_count(0)
    expect(detail_page.locator("#asset-tag-list .asset-tag-item")).to_have_count(1)


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")

    username = "asset-tags-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    port = allocate_port()
    fixture_bytes = b"Spatial Asset Hub tag smoke fixture\x00\xff\n"
    checks: list[str] = []

    with tempfile.TemporaryDirectory(prefix="asset-tags-smoke-") as temp_dir:
        work_dir = Path(temp_dir)
        database_path = work_dir / "asset-tags.sqlite3"
        fixture_path = work_dir / "original-file-smoke.bin"
        fixture_path.write_bytes(fixture_bytes)
        downloaded_path = work_dir / "downloaded-original-file.bin"
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(database_path),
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
                page.set_default_timeout(15_000)

                with running_app(port, env, work_dir / "app-first.log") as base_url:
                    login(page, base_url, username, password)
                    page.get_by_test_id("room-assets-tab").click()
                    inventory = page.locator(".room-assets-page")
                    expect(inventory.get_by_role("heading", name="房间设备清单")).to_be_visible()
                    inventory.get_by_label("选择房间").select_option(label="STK-101 · 房间盘点演示间")
                    expect(inventory.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                    rows = inventory.locator(".asset-table tbody tr")
                    expect(rows).to_have_count(len(ASSET_IDS))
                    for asset_id in ASSET_IDS:
                        expect(rows.filter(has_text=asset_id)).to_be_visible()
                    checks.append("真实浏览器打开 STK-101 清单并显示五项脱敏示例资产")

                    first_detail = open_asset_detail(page, context, ASSET_IDS[0])
                    expect(first_detail.locator("#asset-tags-form")).to_be_visible()
                    manage_first_asset_tags(first_detail)
                    first_detail.close()
                    checks.append("从真实清单详情页新增、编辑并删除标签")

                    second_detail = open_asset_detail(page, context, ASSET_IDS[1])
                    add_tag(second_detail, TAG_FILTER)
                    second_detail.close()
                    third_detail = open_asset_detail(page, context, ASSET_IDS[2])
                    add_tag(third_detail, SECOND_TAG_FILTER)
                    third_detail.close()
                    checks.append("通过其他资产详情页为多项资产分配筛选标签")

                    page.get_by_role("button", name="刷新清单", exact=True).click()
                    tag_filters = inventory.locator("fieldset.tag-filters")
                    expect(tag_filters).to_be_visible()
                    tag_filters.get_by_label(TAG_FILTER).check()
                    expect(rows).to_have_count(2)
                    for asset_id in ASSET_IDS[:2]:
                        expect(rows.filter(has_text=asset_id)).to_be_visible()
                    expect(rows.filter(has_text=ASSET_IDS[2])).to_have_count(0)
                    checks.append("单标签筛选只显示带有该标签的两项资产")

                    tag_filters.get_by_label(SECOND_TAG_FILTER).check()
                    expect(rows).to_have_count(3)
                    for asset_id in ASSET_IDS[:3]:
                        expect(rows.filter(has_text=asset_id)).to_be_visible()
                    tag_filters.get_by_label(TAG_FILTER).uncheck()
                    expect(rows).to_have_count(1)
                    expect(rows.filter(has_text=ASSET_IDS[2])).to_be_visible()
                    checks.append("多标签筛选显示并集结果，取消一个标签后结果同步收窄")

                    tag_filters.get_by_label(SECOND_TAG_FILTER).uncheck()
                    upload_row = rows.filter(has_text=ASSET_IDS[0])
                    upload_row.get_by_label(f"上传或替换资产 {ASSET_IDS[0]} 的原文件").set_input_files(
                        str(fixture_path)
                    )
                    expect(inventory.get_by_role("status")).to_contain_text(
                        f"资产 {ASSET_IDS[0]} 的原文件已上传：{fixture_path.name}"
                    )
                    with page.expect_download() as first_download_info:
                        upload_row.get_by_role("button", name="下载原文件", exact=True).click()
                    first_download_info.value.save_as(str(downloaded_path))
                    if downloaded_path.read_bytes() != fixture_bytes:
                        raise AssertionError("通过真实 UI 下载的原文件字节与上传内容不一致。")
                    checks.append("通过真实清单 UI 上传并下载临时原文件，字节完全匹配")

                context.clear_cookies()
                with running_app(port, env, work_dir / "app-restarted.log") as base_url:
                    login(page, base_url, username, password)
                    tags_response = page.request.get(f"{base_url}/api/assets/{ASSET_IDS[0]}")
                    if tags_response.status != 200 or tags_response.json().get("tags") != [TAG_FILTER]:
                        raise AssertionError(
                            f"重启后资产标签未能从 API 恢复：HTTP {tags_response.status}，"
                            f"{tags_response.text()}"
                        )
                    file_response = page.request.get(
                        f"{base_url}/api/assets/{ASSET_IDS[0]}/original-file"
                    )
                    if file_response.status != 200 or file_response.body() != fixture_bytes:
                        raise AssertionError(
                            f"重启后原文件未能按原始字节下载：HTTP {file_response.status}。"
                        )
                    checks.append("重启 FastAPI 并复用同一 SQLite 后，标签 API 和原文件下载均保留")

                    page.get_by_test_id("room-assets-tab").click()
                    inventory = page.locator(".room-assets-page")
                    inventory.get_by_label("选择房间").select_option(label="STK-101 · 房间盘点演示间")
                    rows = inventory.locator(".asset-table tbody tr")
                    row = rows.filter(has_text=ASSET_IDS[0])
                    expect(row).to_contain_text(TAG_FILTER)
                    with page.expect_download() as restarted_download_info:
                        row.get_by_role("button", name="下载原文件", exact=True).click()
                    restarted_download_info.value.save_as(str(downloaded_path))
                    if downloaded_path.read_bytes() != fixture_bytes:
                        raise AssertionError("重启后从清单 UI 下载的原文件字节与上传内容不一致。")
                    checks.append("重新登录后，房间清单显示持久化标签并再次完成原文件 UI 下载")
                context.close()
            finally:
                browser.close()

    return {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "room_code": ROOM_CODE,
        "asset_ids": ASSET_IDS,
        "checks": checks,
        "temporary_data": "SQLite database, fixture, logs, and downloads removed on exit",
    }


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(
            f"缺少 Python 浏览器依赖（{error}），请在当前 Python 环境安装 playwright。",
            file=sys.stderr,
        )
        raise SystemExit(1) from error
    except Exception as error:
        print(f"资产标签真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
