#!/usr/bin/env python3
"""用真实浏览器验证借还设备目录的类型、标签筛选及资产原文件下载。"""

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
SAMPLE_MODEL = ROOT / "examples/asset_download/sample-triangle.obj"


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
    if not SAMPLE_MODEL.is_file():
        raise RuntimeError(f"找不到模型样例文件：{SAMPLE_MODEL}")

    output_dir.mkdir(parents=True, exist_ok=True)
    username = "asset-filter-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    suffix = secrets.token_hex(4).upper()
    asset_ids = {
        "a": f"AF-SMOKE-{suffix}-A",
        "b": f"AF-SMOKE-{suffix}-B",
        "c": f"AF-SMOKE-{suffix}-C",
    }
    asset_type_one = f"AF-Type-One-{suffix}"
    asset_type_two = f"AF-Type-Two-{suffix}"
    asset_tag_one = f"AF-Tag-One-{suffix}"
    asset_tag_two = f"AF-Tag-Two-{suffix}"
    fixture_assets = [
        {"key": "a", "type": asset_type_one, "tag": asset_tag_one},
        {"key": "b", "type": asset_type_one, "tag": asset_tag_two},
        {"key": "c", "type": asset_type_two, "tag": asset_tag_one},
    ]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    with tempfile.TemporaryDirectory(prefix="asset-filter-smoke-") as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "assets.sqlite3"),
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
                browser_errors: list[str] = []
                page.on(
                    "console",
                    lambda message: browser_errors.append(
                        f"console.error: {message.text}"
                    )
                    if message.type == "error"
                    else None,
                )
                page.on("pageerror", lambda error: browser_errors.append(str(error)))
                page.on(
                    "response",
                    lambda response: browser_errors.append(
                        f"HTTP {response.status}: {response.url}"
                    )
                    if response.status >= 500
                    else None,
                )
                page.set_default_timeout(15_000)
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    created_assets = page.evaluate(
                        """async ({assets, suffix}) => {
                          const responses = [];
                          for (const asset of assets) {
                            const assetId = `AF-SMOKE-${suffix}-${asset.key.toUpperCase()}`;
                            const created = await fetch('/api/assets', {
                              method: 'POST',
                              headers: {'Content-Type': 'application/json'},
                              body: JSON.stringify({
                                asset_id: assetId,
                                name: `资产筛选验收 ${asset.key.toUpperCase()}`,
                                asset_type: asset.type,
                              }),
                            });
                            if (created.status !== 201) {
                              throw new Error(`创建 ${assetId} 失败：HTTP ${created.status}`);
                            }
                            responses.push({asset_id: assetId, create_status: created.status});
                            const tagged = await fetch(`/api/assets/${encodeURIComponent(assetId)}/tags`, {
                              method: 'PATCH',
                              headers: {'Content-Type': 'application/json'},
                              body: JSON.stringify({tags: [asset.tag]}),
                            });
                            if (!tagged.ok) {
                              throw new Error(`设置 ${assetId} 标签失败：HTTP ${tagged.status}`);
                            }
                            responses[responses.length - 1].tag_status = tagged.status;
                          }
                          return responses;
                        }""",
                        {"assets": fixture_assets, "suffix": suffix},
                    )
                    if len(created_assets) != len(fixture_assets):
                        raise AssertionError(f"测试资产创建数量异常：{created_assets}")

                    page.get_by_role("button", name="资产借还与到期", exact=True).click()
                    expect(page.get_by_role("heading", name="资产借还看板")).to_be_visible()
                    catalog = page.locator(
                        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
                    )

                    def assert_visible_asset_ids(expected_ids: set[str]) -> None:
                        rows = catalog.locator("tbody tr")
                        expect(rows).to_have_count(len(expected_ids))
                        row_texts = [rows.nth(index).inner_text() for index in range(len(expected_ids))]
                        actual_ids = {
                            asset_id
                            for asset_id in asset_ids.values()
                            if any(asset_id in text for text in row_texts)
                        }
                        if actual_ids != expected_ids:
                            raise AssertionError(
                                f"目录设备不符：预期 {sorted(expected_ids)}，实际 {sorted(actual_ids)}"
                            )

                    type_filter = page.get_by_test_id("asset-type-filter")
                    tag_filter = page.get_by_test_id("asset-tag-filter")
                    type_filter.select_option(label=asset_type_one)
                    assert_visible_asset_ids({asset_ids["a"], asset_ids["b"]})
                    checks.append("按资产类型筛选后仅显示匹配的 A、B 两项测试资产")

                    type_filter.select_option(label="全部类型")
                    tag_filter.select_option(label=asset_tag_one)
                    assert_visible_asset_ids({asset_ids["a"], asset_ids["c"]})
                    checks.append("按资产标签筛选后仅显示匹配的 A、C 两项测试资产")

                    type_filter.select_option(label=asset_type_one)
                    assert_visible_asset_ids({asset_ids["a"]})
                    checks.append("同时选择类型与标签后取交集，仅显示 A 测试资产")

                    type_filter.select_option(label=asset_type_two)
                    tag_filter.select_option(label=asset_tag_two)
                    expect(page.get_by_text("没有符合筛选条件的设备。", exact=True)).to_be_visible()
                    checks.append("组合筛选无匹配项时显示简体中文提示")

                    type_filter.select_option(label=asset_type_one)
                    tag_filter.select_option(label=asset_tag_one)
                    assert_visible_asset_ids({asset_ids["a"]})
                    catalog.get_by_role("link", name=f"资产筛选验收 A").click()
                    expect(page.get_by_role("heading", name="三维模型")).to_be_visible()
                    page.get_by_label("选择模型文件").set_input_files(str(SAMPLE_MODEL))
                    with page.expect_response(
                        lambda response: response.request.method == "PUT"
                        and response.url.endswith(f"/api/assets/{asset_ids['a']}/model")
                    ) as upload_response_info:
                        page.get_by_role("button", name="导入模型", exact=True).click()
                    if upload_response_info.value.status != 200:
                        raise AssertionError(
                            f"测试模型上传失败：HTTP {upload_response_info.value.status}"
                        )
                    original_link = page.get_by_role("link", name="下载原文件")
                    expect(original_link).to_be_visible()
                    downloaded_path = work_dir / "downloaded-original.obj"
                    with page.expect_download() as download_info:
                        original_link.click()
                    download = download_info.value
                    download.save_as(str(downloaded_path))
                    downloaded_bytes = downloaded_path.read_bytes()
                    if downloaded_bytes != SAMPLE_MODEL.read_bytes():
                        raise AssertionError("资产详情页下载的原文件字节与上传样例不一致。")
                    checks.append("从资产详情页下载原文件，并确认下载字节与上传 OBJ 样例一致")
                    context.close()
                if browser_errors:
                    raise AssertionError(
                        "浏览器发现错误：" + "；".join(browser_errors)
                    )
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "asset_ids": asset_ids,
        "asset_type_one": asset_type_one,
        "asset_type_two": asset_type_two,
        "asset_tag_one": asset_tag_one,
        "asset_tag_two": asset_tag_two,
        "original_filename": SAMPLE_MODEL.name,
        "original_bytes": SAMPLE_MODEL.stat().st_size,
        "original_download_matches_source": True,
        "checks": checks,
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
        default=None,
        help="脱敏验收 JSON 结果的保存目录",
    )
    args = parser.parse_args()
    output_dir = args.output_dir or Path(
        tempfile.mkdtemp(prefix="asset-filter-smoke-evidence-")
    )
    result = verify(output_dir)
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
        print(f"资产筛选真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1)
