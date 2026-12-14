#!/usr/bin/env python3
"""Exercise asset dependency uploads and offline packages in Chromium."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile, is_zipfile

ROOT = Path(__file__).resolve().parents[1]
GLTF_ASSET_ID = "EQ-A105-001"
GLB_ASSET_ID = "EQ-A105-002"
SAMPLE_DIR = ROOT / "examples/asset_download/gltf-offline-sample"
GLTF_NAME = "sample-textured-triangle.gltf"
BUFFER_PATH = "geometry/sample-textured-triangle.bin"
TEXTURE_PATH = "textures/sample-texture.png"
EXTRA_NAME = "not-referenced.txt"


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
                        "FastAPI 启动失败；请检查保留的应用日志："
                        f"{log_path}"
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
            lambda response: failures["server_5xx"].append(
                f"{response.status} {response.request.method} "
                f"{urlsplit(response.url).path}"
            )
            if response.status >= 500
            else None,
        )

    context.on("page", watch_page)


def _assert_browser_clean(failures: dict[str, list[str]]) -> None:
    problems = [f"{name}: {items}" for name, items in failures.items() if items]
    if problems:
        raise AssertionError("浏览器错误或服务端 5xx：" + "；".join(problems))


def _open_asset(page, asset_id: str, base_url: str) -> None:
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


def _upload_model(
    page,
    asset_id: str,
    main_file: Path,
    dependency_directory: Path | None = None,
) -> int:
    form = page.locator("#asset-model-form")
    form.locator("#asset-model-file").set_input_files(str(main_file))
    if dependency_directory is not None:
        dependency_input = form.locator("#asset-model-dependencies")
        dependency_input.set_input_files(str(dependency_directory))
    button = form.get_by_role("button", name=re.compile(r"^(导入模型|替换模型)$"))
    with page.expect_navigation(wait_until="load"):
        with page.expect_response(
            lambda response: response.request.method == "PUT"
            and urlsplit(response.url).path == f"/api/assets/{asset_id}/model"
        ) as response_info:
            button.click()
    response = response_info.value
    if response.status != 200:
        raise AssertionError(f"模型上传接口返回 HTTP {response.status}。")
    return response.status


def _manifest_response(page, base_url: str, model_id: int) -> dict:
    response = page.request.get(
        f"{base_url}/api/asset-models/{model_id}/offline-package/manifest"
    )
    if response.status != 200:
        raise AssertionError(f"离线包清单返回 HTTP {response.status}。")
    return response.json()


def _save_screenshot(page, output_dir: Path, name: str, screenshots: list[str]) -> None:
    path = output_dir / "screenshots" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(path), full_page=True)
    screenshots.append(str(path))


def _make_glb() -> bytes:
    document = json.dumps(
        {"asset": {"version": "2.0", "generator": "offline-package-smoke"}},
        separators=(",", ":"),
    ).encode("utf-8")
    document += b" " * ((-len(document)) % 4)
    total_length = 12 + 8 + len(document)
    return (
        struct.pack("<4sII", b"glTF", 2, total_length)
        + struct.pack("<II", len(document), 0x4E4F534A)
        + document
    )


def _assert_paths(manifest: dict, expected: set[str]) -> None:
    actual = {item["path"] for item in manifest.get("files", [])}
    if actual != expected:
        raise AssertionError(f"清单文件路径不符：预期 {sorted(expected)}，实际 {sorted(actual)}")


def verify(output_dir: Path) -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    report_path = output_dir / "report.json"
    app_log = output_dir / "app.log"
    screenshots: list[str] = []
    checks: list[str] = []
    failures: dict[str, list[str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_5xx": [],
    }
    report: dict[str, object] = {
        "status": "running",
        "verified_at": datetime.now(UTC).isoformat(),
        "assets": [GLTF_ASSET_ID, GLB_ASSET_ID],
        "checks": checks,
        "screenshots": screenshots,
        "browser_errors": failures,
        "application_log": str(app_log),
        "notes": [
            "当前资产模型预览不支持 glTF/GLB；仅检查资产详情、清单及下载字节，未声称渲染或视觉重开提取后的 glTF。"
        ],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        if not (ROOT / "frontend/dist/index.html").is_file():
            raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")
        fixture_paths = (GLTF_NAME, BUFFER_PATH, TEXTURE_PATH)
        for fixture_path in fixture_paths:
            if not (SAMPLE_DIR / fixture_path).is_file():
                raise RuntimeError(f"缺少脱敏 glTF 示例文件：{SAMPLE_DIR / fixture_path}")

        fixture_root = output_dir / "fixtures"
        complete_dir = fixture_root / "complete" / "gltf-offline-sample"
        missing_dir = fixture_root / "missing-texture" / "gltf-offline-sample"
        for destination in (complete_dir, missing_dir):
            destination.mkdir(parents=True)
        for relative_path in fixture_paths:
            source = SAMPLE_DIR / relative_path
            (complete_dir / relative_path).parent.mkdir(parents=True, exist_ok=True)
            (complete_dir / relative_path).write_bytes(source.read_bytes())
            if relative_path != TEXTURE_PATH:
                (missing_dir / relative_path).parent.mkdir(parents=True, exist_ok=True)
                (missing_dir / relative_path).write_bytes(source.read_bytes())
        (complete_dir / EXTRA_NAME).write_text(
            "This file is deliberately not referenced by the glTF.\n", encoding="utf-8"
        )
        (missing_dir / EXTRA_NAME).write_bytes((complete_dir / EXTRA_NAME).read_bytes())

        glb_path = fixture_root / "sample-minimal.glb"
        glb_path.write_bytes(_make_glb())
        username = "offline-asset-package-smoke-admin"
        password = secrets.token_urlsafe(32)
        users = {username: {"password": password, "role": "admin"}}
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(output_dir / "offline-package.sqlite3"),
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
                _attach_browser_monitors(context, failures)
                page = context.new_page()
                page.set_default_timeout(20_000)
                with running_app(port, env, app_log) as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")
                    session_user = page.evaluate(
                        "async () => await (await fetch('/auth/me')).json()"
                    )
                    if session_user != {"username": username, "role": "admin"}:
                        raise AssertionError(f"管理员会话异常：{session_user}")
                    checks.append("以隔离管理员会话启动真实浏览器并打开种子资产")

                    _open_asset(page, GLTF_ASSET_ID, base_url)
                    upload_statuses = [
                        _upload_model(
                            page,
                            GLTF_ASSET_ID,
                            missing_dir / GLTF_NAME,
                            missing_dir,
                        )
                    ]
                    expect(page.locator("#asset-package-tools")).to_be_visible()
                    expect(page.locator("#asset-model-preview")).to_contain_text("暂不支持预览")
                    expect(page.locator("#asset-model-preview img")).to_have_count(0)
                    page.get_by_role("button", name="查看离线包清单").click()
                    status = page.locator("#asset-package-status")
                    expect(status).to_contain_text("离线包不完整")
                    expect(status).to_have_class("asset-package-warning")
                    expect(page.get_by_role("link", name="下载完整离线 ZIP")).to_have_count(0)
                    missing_manifest = page.locator("#asset-package-manifest")
                    expect(missing_manifest).to_contain_text(TEXTURE_PATH)
                    missing_model_id = page.locator("#asset-package-tools").get_attribute("data-manifest-url")
                    missing_response = page.request.get(f"{base_url}{missing_model_id}")
                    if missing_response.status != 200:
                        raise AssertionError(
                            f"缺依赖清单 API 返回 HTTP {missing_response.status}。"
                        )
                    missing_data = missing_response.json()
                    if missing_data.get("complete") is not False:
                        raise AssertionError("缺少纹理时清单错误地报告 complete=true。")
                    if missing_data.get("missing_dependencies") != [TEXTURE_PATH]:
                        raise AssertionError(
                            f"缺少依赖列表不符：{missing_data.get('missing_dependencies')}"
                        )
                    _assert_paths(missing_data, {GLTF_NAME, BUFFER_PATH})
                    if missing_data.get("unsupported_dependencies"):
                        raise AssertionError("缺纹理用例出现意外的不支持依赖。")
                    missing_download = page.request.get(
                        f"{base_url}/api/asset-models/{_model_id_from_url(missing_data['download_url'])}"
                        "/offline-package/download"
                    )
                    if missing_download.status != 409:
                        raise AssertionError(
                            "缺少纹理时离线 ZIP 下载未明确拒绝："
                            f"HTTP {missing_download.status}。"
                        )
                    _save_screenshot(
                        page, output_dir, "01-missing-texture-warning.png", screenshots
                    )
                    checks.append(
                        "缺少纹理时 UI 明示不完整、清单标记 complete=false，"
                        "隐藏下载入口且 ZIP API 返回 HTTP 409"
                    )

                    upload_statuses.append(
                        _upload_model(
                            page,
                            GLTF_ASSET_ID,
                            complete_dir / GLTF_NAME,
                            complete_dir,
                        )
                    )
                    expect(page.locator("#asset-package-tools")).to_be_visible()
                    page.get_by_role("button", name="查看离线包清单").click()
                    expect(page.locator("#asset-package-status")).to_contain_text(
                        "清单完整"
                    )
                    zip_link = page.get_by_role("link", name="下载完整离线 ZIP", exact=True)
                    expect(zip_link).to_be_visible()
                    complete_url = zip_link.get_attribute("href")
                    if not complete_url:
                        raise AssertionError("完整离线包下载入口缺少 URL。")
                    complete_response = page.request.get(f"{base_url}{complete_url}")
                    if complete_response.status != 200:
                        raise AssertionError(
                            f"完整离线 ZIP API 返回 HTTP {complete_response.status}。"
                        )
                    complete_manifest = _manifest_response(page, base_url, _model_id_from_url(complete_url))
                    expected_paths = {GLTF_NAME, BUFFER_PATH, TEXTURE_PATH}
                    _assert_paths(complete_manifest, expected_paths)
                    if complete_manifest.get("complete") is not True:
                        raise AssertionError("具有全部依赖时清单未报告 complete=true。")
                    if complete_manifest.get("missing_dependencies") or complete_manifest.get(
                        "unsupported_dependencies"
                    ):
                        raise AssertionError("完整包清单仍包含缺失或不支持依赖。")

                    zip_path = output_dir / "offline-package.zip"
                    with page.expect_download() as download_info:
                        zip_link.click()
                    zip_download = download_info.value
                    zip_download.save_as(str(zip_path))
                    if not is_zipfile(zip_path):
                        raise AssertionError("浏览器下载的 glTF 离线包不是 ZIP。")
                    extraction_dir = output_dir / "extracted-package"
                    extraction_dir.mkdir()
                    with ZipFile(zip_path) as archive:
                        if archive.testzip() is not None:
                            raise AssertionError("离线 ZIP CRC 校验失败。")
                        zip_paths = set(archive.namelist())
                        if zip_paths != expected_paths:
                            raise AssertionError(
                                f"ZIP 路径不符：预期 {sorted(expected_paths)}，实际 {sorted(zip_paths)}"
                            )
                        if EXTRA_NAME in zip_paths or any("not-referenced" in path for path in zip_paths):
                            raise AssertionError("ZIP 错误包含未引用的上传依赖。")
                        archive.extractall(extraction_dir)
                    expected_bytes = {
                        GLTF_NAME: (complete_dir / GLTF_NAME).read_bytes(),
                        BUFFER_PATH: (complete_dir / BUFFER_PATH).read_bytes(),
                        TEXTURE_PATH: (complete_dir / TEXTURE_PATH).read_bytes(),
                    }
                    for relative_path, original in expected_bytes.items():
                        extracted = extraction_dir / relative_path
                        if not extracted.is_file() or extracted.read_bytes() != original:
                            raise AssertionError(f"提取文件与上传原字节不一致：{relative_path}")
                    extracted_gltf = json.loads(
                        (extraction_dir / GLTF_NAME).read_text(encoding="utf-8")
                    )
                    referenced_paths = {
                        unquote(entry["uri"])
                        for section in ("buffers", "images")
                        for entry in extracted_gltf.get(section, [])
                        if isinstance(entry, dict)
                        and isinstance(entry.get("uri"), str)
                        and not entry["uri"].startswith("data:")
                    }
                    expected_dependencies = {BUFFER_PATH, TEXTURE_PATH}
                    if referenced_paths != expected_dependencies:
                        raise AssertionError(
                            "样例 glTF 实际依赖 URI 与预期相对路径不符："
                            f"{sorted(referenced_paths)}"
                        )
                    for relative_path in referenced_paths:
                        if not (extraction_dir / relative_path).is_file():
                            raise AssertionError(
                                f"提取后的 glTF 相对依赖不存在：{relative_path}"
                            )
                    expect(page.locator("#asset-model-preview")).to_contain_text(GLTF_NAME)
                    expect(page.locator("#asset-model-preview")).to_contain_text("暂不支持预览")
                    expect(page.locator("#asset-model-preview img")).to_have_count(0)
                    _save_screenshot(page, output_dir, "02-complete-gltf-manifest.png", screenshots)
                    checks.append(
                        "完整 glTF 包由浏览器下载并提取到独立目录，"
                        "嵌套 URI 相对路径可解析，ZIP 仅含两项真实引用依赖且字节逐项一致"
                    )

                    _open_asset(page, GLB_ASSET_ID, base_url)
                    upload_statuses.append(_upload_model(page, GLB_ASSET_ID, glb_path))
                    page.get_by_role("button", name="查看离线包清单").click()
                    glb_link = page.get_by_role(
                        "link", name="下载 GLB 原文件（不压缩）", exact=True
                    )
                    expect(glb_link).to_be_visible()
                    glb_manifest_url = page.locator("#asset-package-tools").get_attribute(
                        "data-manifest-url"
                    )
                    manifest_response = page.request.get(f"{base_url}{glb_manifest_url}")
                    if manifest_response.status != 200:
                        raise AssertionError(
                            f"GLB 清单 API 返回 HTTP {manifest_response.status}。"
                        )
                    glb_manifest = manifest_response.json()
                    if glb_manifest.get("complete") is not True:
                        raise AssertionError("GLB 单文件清单未报告 complete=true。")
                    _assert_paths(glb_manifest, {glb_path.name})
                    _save_screenshot(page, output_dir, "03-glb-raw-download.png", screenshots)
                    with page.expect_download() as download_info:
                        glb_link.click()
                    glb_download = download_info.value
                    glb_download_path = output_dir / "downloaded-sample.glb"
                    glb_download.save_as(str(glb_download_path))
                    if is_zipfile(glb_download_path):
                        raise AssertionError("GLB 原文件下载意外返回 ZIP。")
                    if glb_download_path.read_bytes() != glb_path.read_bytes():
                        raise AssertionError("GLB 下载字节与上传原文件不一致。")
                    checks.append("GLB 清单提供非压缩原文件下载，浏览器下载字节与上传内容完全一致")
                    report["upload_statuses"] = upload_statuses
                    report["offline_zip"] = {
                        "path": str(zip_path),
                        "extracted_to": str(extraction_dir),
                        "entries": sorted(zip_paths),
                    }
                    report["downloaded_glb"] = {
                        "path": str(glb_download_path),
                        "bytes": glb_download_path.stat().st_size,
                    }
                    _assert_browser_clean(failures)
                context.close()
            finally:
                browser.close()
        report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        report["checks"] = checks
        report["screenshots"] = screenshots
        report["browser_errors"] = failures
        report["report"] = str(report_path)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report


def _model_id_from_url(url: str) -> int:
    parts = urlsplit(url)
    prefix = "/api/asset-models/"
    if not parts.path.startswith(prefix):
        raise AssertionError(f"离线包下载 URL 异常：{url}")
    return int(parts.path[len(prefix) :].split("/", 1)[0])


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.output_dir.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ImportError as error:
        print(
            f"缺少浏览器依赖（{error}），请使用安装 Playwright 与 Chromium 的 Python 环境。",
            file=sys.stderr,
        )
        raise SystemExit(1) from error
    except Exception as error:
        print(f"离线资产包真实浏览器烟测失败：{error}", file=sys.stderr)
        raise SystemExit(1) from error
