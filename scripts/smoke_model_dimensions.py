#!/usr/bin/env python3
"""使用真实浏览器验证模型尺寸、单位提示和包围盒切换。"""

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
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-A105-001"
EXPECTED_SAMPLE_DIMENSIONS = [5.0, 2.85, 3.4]
EXPECTED_BAKED_DIMENSIONS = [6.0, 1.5, 8.0]
UNKNOWN_UNIT_LABEL = "模型单位（文件未声明物理单位）"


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


def _attach_browser_monitors(context, failures: dict[str, list[str]]) -> None:
    def watch_page(page) -> None:
        page.on(
            "console",
            lambda message: failures["console_errors"].append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))
        page.on(
            "response",
            lambda response: failures["server_errors"].append(
                f"{response.status} {response.request.method} {urlsplit(response.url).path}"
            )
            if response.status >= 500
            else None,
        )

    context.on("page", watch_page)


def _assert_browser_clean(failures: dict[str, list[str]]) -> None:
    problems = [f"{name}: {items}" for name, items in failures.items() if items]
    if problems:
        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))


def _open_asset_from_list(page, asset_id: str, base_url: str) -> None:
    page.goto(f"{base_url}/")
    page.get_by_role("button", name="资产借还与到期", exact=True).click()
    page.get_by_label("搜索设备").fill(asset_id)
    catalog = page.locator(
        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
    )
    row = catalog.locator("tbody tr").filter(has_text=asset_id)
    link = row.locator("a.checkout-asset-link").first
    link.wait_for(state="visible")
    link.click()
    page.wait_for_url(f"{base_url}/assets/{asset_id}")
    page.locator("#asset-model-form").wait_for(state="visible")


def _upload_model(page, asset_id: str, model_path: Path) -> dict[str, object]:
    form = page.locator("#asset-model-form")
    form.locator('input[type="file"]').set_input_files(str(model_path))
    upload_button = form.get_by_role(
        "button", name=re.compile(r"^(?:导入模型|替换模型)$")
    )
    upload_button.wait_for(state="visible")
    page.evaluate(
        """expectedPath => {
          const key = "__modelDimensionsSmokeUpload";
          localStorage.removeItem(key);
          const originalFetch = window.fetch.bind(window);
          window.fetch = async (...args) => {
            const response = await originalFetch(...args);
            const request = args[0];
            const requestUrl = typeof request === "string" ? request : request.url;
            const method = (args[1]?.method ?? request.method ?? "GET").toUpperCase();
            const path = new URL(requestUrl, window.location.href).pathname;
            if (method === "PUT" && path === expectedPath && response.ok) {
              localStorage.setItem(key, JSON.stringify(await response.clone().json()));
            }
            return response;
          };
        }""",
        f"/api/assets/{asset_id}/model",
    )
    with page.expect_navigation(wait_until="load"):
        upload_button.click()
    result = page.evaluate(
        """() => {
          const key = "__modelDimensionsSmokeUpload";
          const value = localStorage.getItem(key);
          localStorage.removeItem(key);
          return value ? JSON.parse(value) : null;
        }"""
    )
    if not isinstance(result, dict):
        raise AssertionError("模型上传成功响应未被烟测捕获。")
    return result


def _make_baked_transform_fixture(path: Path) -> None:
    vertices = (
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 3.0, 0.0),
        (0.0, 3.0, 0.0),
        (0.0, 0.0, 4.0),
        (2.0, 0.0, 4.0),
        (2.0, 3.0, 4.0),
        (0.0, 3.0, 4.0),
    )
    scale = (3.0, 0.5, -2.0)
    translation = (-8.0, -4.0, 5.0)
    transformed = [
        tuple(
            point[axis] * scale[axis] + translation[axis]
            for axis in range(3)
        )
        for point in vertices
    ]
    content = "".join(
        "v " + " ".join(f"{coordinate:g}" for coordinate in point) + "\n"
        for point in transformed
    )
    content += """f 1 4 3 2
f 5 6 7 8
f 1 2 6 5
f 2 3 7 6
f 3 4 8 7
f 4 1 5 8
"""
    path.write_text(content, encoding="utf-8")


def _assert_dimensions(
    metadata: dict[str, object], expected: list[float], filename: str
) -> None:
    if metadata.get("filename") != filename:
        raise AssertionError(f"模型文件名不符：{metadata}")
    actual = metadata.get("dimensions")
    if not isinstance(actual, list) or len(actual) != 3:
        raise AssertionError(f"模型尺寸缺失或格式错误：{metadata}")
    if any(abs(float(value) - wanted) > 1e-9 for value, wanted in zip(actual, expected)):
        raise AssertionError(f"模型尺寸不符，预期 {expected}，实际 {actual}。")
    if metadata.get("unit_label") != UNKNOWN_UNIT_LABEL:
        raise AssertionError(f"模型单位提示不符：{metadata.get('unit_label')!r}")


def _read_page_values(page) -> dict[str, str]:
    return {
        "dimensions": page.locator("#model-dimensions").inner_text().strip(),
        "unit_note": page.locator("#model-unit-note").inner_text().strip(),
        "scale_reference": page.locator("#model-scale-reference").inner_text().strip(),
    }


def _capture_bbox_states(page, screenshot_dir: Path) -> dict[str, object]:
    from playwright.sync_api import expect

    toggle = page.locator("#model-bounds-toggle")
    overlay = page.locator("#model-bounding-box")
    preview = page.locator("#asset-model-preview img")
    expect(toggle).to_be_checked()
    expect(overlay).to_be_visible()
    if overlay.locator("line").count() != 12:
        raise AssertionError("模型包围盒应包含 12 条边。")
    labels = overlay.locator("text").all_text_contents()
    if labels != ["X", "Y", "Z"]:
        raise AssertionError(f"包围盒轴标签不符：{labels}")
    viewport = page.evaluate(
        """() => {
          const image = document.querySelector('#asset-model-preview img');
          const overlay = document.querySelector('#model-bounding-box');
          const imageRect = image.getBoundingClientRect();
          const overlayRect = overlay.getBoundingClientRect();
          return {
            image: { width: imageRect.width, height: imageRect.height },
            overlay: { width: overlayRect.width, height: overlayRect.height },
            imageNatural: { width: image.naturalWidth, height: image.naturalHeight },
            viewBox: overlay.getAttribute('viewBox'),
          };
        }"""
    )
    if viewport["imageNatural"] != {"width": 720, "height": 540}:
        raise AssertionError(f"预览图片尺寸不符：{viewport}")
    if viewport["viewBox"] != "0 0 720 540" or any(
        abs(viewport["image"][axis] - viewport["overlay"][axis]) > 1
        for axis in ("width", "height")
    ):
        raise AssertionError(f"包围盒和预览未共享视口：{viewport}")

    visible_path = screenshot_dir / "01-bounds-visible.png"
    page.screenshot(path=str(visible_path), full_page=True)
    toggle.uncheck()
    expect(toggle).not_to_be_checked()
    expect(overlay).not_to_be_visible()
    if overlay.evaluate("element => getComputedStyle(element).display") != "none":
        raise AssertionError("关闭包围盒后，SVG 未通过 CSS 隐藏。")
    hidden_path = screenshot_dir / "02-bounds-hidden.png"
    page.screenshot(path=str(hidden_path), full_page=True)
    toggle.check()
    expect(toggle).to_be_checked()
    expect(overlay).to_be_visible()
    return {
        "line_count": 12,
        "axis_labels": labels,
        "viewport": viewport,
        "initially_checked": True,
        "hidden_after_uncheck": True,
        "visible_after_recheck": True,
        "screenshots": [
            visible_path.relative_to(ROOT).as_posix(),
            hidden_path.relative_to(ROOT).as_posix(),
        ],
    }


def verify() -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    static_dir = Path(os.environ["SMOKE_STATIC_DIR"]).resolve()
    if not (static_dir / "index.html").is_file():
        raise RuntimeError(f"生产前端构建缺失：{static_dir}")
    sample_path = ROOT / "backend/sample_data/models/workstation.obj"
    if not sample_path.is_file():
        raise RuntimeError(f"缺少烟测模型文件：{sample_path}")

    username = "model-dimensions-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    artifact_dir = Path(
        os.environ.get("MODEL_DIMENSIONS_ARTIFACT_DIR", ROOT / "artifacts/model-dimensions")
    ).resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    failures = {"console_errors": [], "page_errors": [], "server_errors": []}
    checks: list[str] = []
    upload_metadata: dict[str, object] = {}
    page_values: dict[str, dict[str, str]] = {}
    bbox_states: dict[str, object] = {}
    screenshots: list[str] = []
    with tempfile.TemporaryDirectory(
        prefix="model-dimensions-smoke-", dir=tempfile.gettempdir()
    ) as temp_dir:
        work_dir = Path(temp_dir)
        transformed_path = work_dir / "baked-transform.obj"
        _make_baked_transform_fixture(transformed_path)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "model-dimensions.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        }
        with sync_playwright() as playwright:
            executable_path = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            browser = playwright.chromium.launch(executable_path=executable_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1000})
                _attach_browser_monitors(context, failures)
                page = context.new_page()
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    session_user = page.evaluate(
                        "async () => await (await fetch('/auth/me')).json()"
                    )
                    if session_user != {"username": username, "role": "admin"}:
                        raise AssertionError(f"登录会话身份异常：{session_user}")

                    _open_asset_from_list(page, ASSET_ID, base_url)
                    sample_metadata = _upload_model(page, ASSET_ID, sample_path)
                    _assert_dimensions(
                        sample_metadata, EXPECTED_SAMPLE_DIMENSIONS, "workstation.obj"
                    )
                    upload_metadata["sample"] = sample_metadata
                    dimensions = page.locator("#model-dimensions")
                    expect(dimensions).to_contain_text("X 5 · Y 2.85 · Z 3.4")
                    expect(page.locator("#model-unit-note")).to_have_text(
                        UNKNOWN_UNIT_LABEL
                    )
                    expect(page.locator("#model-scale-reference")).to_contain_text(
                        "比例参考（最长轴＝1）"
                    )
                    page_values["sample"] = _read_page_values(page)
                    bbox_states = _capture_bbox_states(page, artifact_dir)
                    screenshots.extend(bbox_states["screenshots"])
                    checks.append(
                        "工作站 OBJ 显示正确 XYZ 尺寸、未知物理单位提示和最长轴比例参考"
                    )
                    checks.append(
                        "包围盒初始可见，取消勾选隐藏 SVG，再勾选恢复；图像与覆盖层共用 720×540 视口"
                    )

                    baked_metadata = _upload_model(page, ASSET_ID, transformed_path)
                    _assert_dimensions(
                        baked_metadata,
                        EXPECTED_BAKED_DIMENSIONS,
                        "baked-transform.obj",
                    )
                    upload_metadata["baked_transform"] = baked_metadata
                    expect(page.locator("#model-dimensions")).to_contain_text(
                        "X 6 · Y 1.5 · Z 8"
                    )
                    expect(page.locator("#model-unit-note")).to_have_text(
                        UNKNOWN_UNIT_LABEL
                    )
                    page_values["baked_transform"] = _read_page_values(page)
                    transformed_screenshot = artifact_dir / "03-baked-transform.png"
                    page.screenshot(path=str(transformed_screenshot), full_page=True)
                    screenshots.append(
                        transformed_screenshot.relative_to(ROOT).as_posix()
                    )
                    checks.append(
                        "包含非均匀镜像缩放和位移的 OBJ 顶点变换正确计入尺寸"
                    )
                    _assert_browser_clean(failures)
                context.close()
            finally:
                browser.close()

    report = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "asset": ASSET_ID,
        "checks": checks,
        "uploads": upload_metadata,
        "geometry_expectations": {
            "workstation.obj": {
                "expected_dimensions": EXPECTED_SAMPLE_DIMENSIONS,
                "page_values": page_values["sample"],
            },
            "baked-transform.obj": {
                "base_dimensions": [2.0, 3.0, 4.0],
                "vertex_scale": [3.0, 0.5, -2.0],
                "expected_dimensions": EXPECTED_BAKED_DIMENSIONS,
                "transform_kind": "scale and translation are baked into OBJ vertex coordinates; scene-node transforms are not supported",
                "page_values": page_values["baked_transform"],
            },
        },
        "page_values": page_values,
        "bounding_box": bbox_states,
        "screenshots": screenshots,
        "browser_errors": failures,
    }
    (artifact_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except ImportError as error:
        print(f"缺少 Python 浏览器或后端依赖（{error}）。", file=sys.stderr)
        raise SystemExit(1) from error
    except Exception as error:
        print(f"模型尺寸真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
