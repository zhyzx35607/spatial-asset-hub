#!/usr/bin/env python3
"""Use a real browser and isolated app to verify asset-library filters."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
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
MODEL_FIXTURES = {
    "obj": ROOT / "backend/sample_data/models/workstation.obj",
    "stl": ROOT / "examples/asset_download/sample-triangle.stl",
    "ply": ROOT / "backend/sample_data/models/camera.ply",
}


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
                        f"FastAPI 启动失败：{log_path.read_text(encoding='utf-8')[-3000:]}"
                    )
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


def verify(output_dir: Path) -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm run build。")
    for model_path in MODEL_FIXTURES.values():
        if not model_path.is_file():
            raise RuntimeError(f"缺少烟测模型文件：{model_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    username = "asset-library-filter-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    suffix = secrets.token_hex(4).upper()
    asset_type = f"ALF-Type-{suffix}"
    asset_ids = {
        "obj": f"ALF-SMOKE-{suffix}-OBJ",
        "stl": f"ALF-SMOKE-{suffix}-STL",
        "ply": f"ALF-SMOKE-{suffix}-PLY",
        "no_model": f"ALF-SMOKE-{suffix}-NO-MODEL",
    }
    fixtures = [
        {"key": key, "asset_id": asset_id, "filename": MODEL_FIXTURES[key].name}
        for key, asset_id in asset_ids.items()
        if key in MODEL_FIXTURES
    ]
    fixtures.append(
        {"key": "no_model", "asset_id": asset_ids["no_model"], "filename": None}
    )

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    browser_errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="asset-library-filter-smoke-") as temp_dir:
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
            browser_path = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or shutil.which(
                "google-chrome"
            )
            browser = playwright.chromium.launch(executable_path=browser_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                page = context.new_page()
                page.set_default_timeout(15_000)
                page.on(
                    "console",
                    lambda message: browser_errors.append(f"console.error: {message.text}")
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

                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    fixture_payload = []
                    for fixture in fixtures:
                        payload = {**fixture, "asset_type": asset_type}
                        model_key = fixture["key"]
                        if model_key in MODEL_FIXTURES:
                            payload["model_base64"] = base64.b64encode(
                                MODEL_FIXTURES[model_key].read_bytes()
                            ).decode("ascii")
                        fixture_payload.append(payload)

                    created = page.evaluate(
                        """async ({fixtures}) => {
                          const results = [];
                          for (const fixture of fixtures) {
                            const createResponse = await fetch('/api/assets', {
                              method: 'POST',
                              headers: {'Content-Type': 'application/json'},
                              body: JSON.stringify({
                                asset_id: fixture.asset_id,
                                name: `资产库筛选烟测 ${fixture.key}`,
                                asset_type: fixture.asset_type,
                              }),
                            });
                            if (createResponse.status !== 201) {
                              throw new Error(`创建 ${fixture.asset_id} 失败：HTTP ${createResponse.status}`);
                            }
                            const result = {asset_id: fixture.asset_id, create_status: createResponse.status};
                            if (fixture.model_base64) {
                              const binary = atob(fixture.model_base64);
                              const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
                              const form = new FormData();
                              form.append('file', new Blob([bytes]), fixture.filename);
                              const uploadResponse = await fetch(
                                `/api/assets/${encodeURIComponent(fixture.asset_id)}/model`,
                                {method: 'PUT', body: form},
                              );
                              if (uploadResponse.status !== 200) {
                                throw new Error(`上传 ${fixture.filename} 失败：HTTP ${uploadResponse.status}`);
                              }
                              result.upload_status = uploadResponse.status;
                            }
                            results.push(result);
                          }
                          return results;
                        }""",
                        {"fixtures": fixture_payload},
                    )
                    if len(created) != len(fixtures):
                        raise AssertionError(f"测试资产创建数量异常：{created}")
                    checks.append("通过真实 HTTP 接口创建 4 项隔离资产，并上传 OBJ、STL、PLY 样例")

                    page.get_by_role("button", name="资产借还与到期", exact=True).click()
                    expect(page.get_by_role("heading", name="资产借还看板")).to_be_visible()
                    catalog = page.locator(
                        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
                    )
                    rows = catalog.locator("tbody tr")
                    result_count = page.get_by_test_id("asset-filter-result-count")

                    def assert_visible_assets(expected_ids: set[str]) -> None:
                        expect(rows).to_have_count(len(expected_ids))
                        row_texts = [rows.nth(index).inner_text() for index in range(len(expected_ids))]
                        visible_fixture_ids = {
                            asset_id
                            for asset_id in asset_ids.values()
                            if any(asset_id in row_text for row_text in row_texts)
                        }
                        if visible_fixture_ids != expected_ids:
                            raise AssertionError(
                                f"列表资产不符：预期 {sorted(expected_ids)}，"
                                f"实际 {sorted(visible_fixture_ids)}；行={row_texts}"
                            )
                        expect(result_count).to_have_text(
                            re.compile(rf"当前筛选结果\s+{len(expected_ids)}\s+台")
                        )

                    expect(rows.first).to_be_visible()
                    baseline_rows = [rows.nth(index).inner_text() for index in range(rows.count())]
                    baseline_count = len(baseline_rows)
                    if baseline_count < len(asset_ids):
                        raise AssertionError(
                            f"无筛选目录缺少烟测资产：总数 {baseline_count}，资产 {asset_ids}"
                        )

                    type_filter = page.get_by_test_id("asset-type-filter")
                    format_filter = page.get_by_test_id("asset-file-format-filter")
                    preview_filter = page.get_by_test_id("asset-preview-status-filter")
                    type_filter.select_option(label=asset_type)
                    assert_visible_assets(set(asset_ids.values()))
                    checks.append("按唯一资产类型筛选后显示全部 4 项测试资产")

                    for file_format, key in (("OBJ", "obj"), ("STL", "stl"), ("PLY", "ply")):
                        format_filter.select_option(label=file_format)
                        assert_visible_assets({asset_ids[key]})
                        checks.append(f"文件格式筛选 {file_format} 仅显示对应测试资产")

                    format_filter.select_option(label="全部格式")
                    preview_filter.select_option(label="可预览")
                    assert_visible_assets({asset_ids["obj"], asset_ids["stl"]})
                    checks.append("预览状态筛选“可预览”仅显示 OBJ 与 STL 资产")

                    preview_filter.select_option(label="无预览")
                    assert_visible_assets({asset_ids["ply"], asset_ids["no_model"]})
                    checks.append("预览状态筛选“无预览”显示不支持 PLY 与未上传模型资产")

                    format_filter.select_option(label="PLY")
                    assert_visible_assets({asset_ids["ply"]})
                    checks.append("组合 PLY 格式与无预览筛选后仅显示 PLY 测试资产")

                    preview_filter.select_option(label="可预览")
                    expect(rows).to_have_count(0)
                    expect(page.get_by_text("没有符合筛选条件的设备。", exact=True)).to_be_visible()
                    expect(result_count).to_have_text(re.compile(r"当前筛选结果\s+0\s+台"))
                    checks.append("组合 PLY 格式与可预览筛选时返回空结果并显示空态")

                    page.get_by_role("button", name="清除设备筛选", exact=True).click()
                    expect(type_filter).to_have_value("")
                    expect(format_filter).to_have_value("")
                    expect(preview_filter).to_have_value("")
                    expect(rows).to_have_count(baseline_count)
                    cleared_rows = [rows.nth(index).inner_text() for index in range(rows.count())]
                    if cleared_rows != baseline_rows:
                        raise AssertionError("清除筛选后目录未恢复到筛选前的完整资产集合。")
                    checks.append("清除筛选重置所有过滤控件并恢复筛选前完整资产目录")

                    if browser_errors:
                        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(browser_errors))
                context.close()
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "asset_type": asset_type,
        "asset_ids": asset_ids,
        "uploaded_models": {key: path.name for key, path in MODEL_FIXTURES.items()},
        "checks": checks,
        "browser_errors": browser_errors,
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
        help="验收 JSON 结果的保存目录",
    )
    args = parser.parse_args()
    output_dir = args.output_dir or Path(
        tempfile.mkdtemp(prefix="asset-library-filter-evidence-")
    )
    result = verify(output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ImportError as error:
        print(
            f"缺少浏览器依赖（{error}），请在 Python 环境安装 playwright 并准备 Chromium。",
            file=sys.stderr,
        )
        raise SystemExit(1)
    except Exception as error:
        print(f"资产库筛选真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1)
