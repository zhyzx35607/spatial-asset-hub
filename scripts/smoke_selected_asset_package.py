#!/usr/bin/env python3
"""用真实浏览器验证所选资产离线交付包和缺失文件提示。"""

from __future__ import annotations

import argparse
import hashlib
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
from pathlib import Path, PurePosixPath
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
ASSET_IDS = [
    "EQ-STK-101-001",
    "EQ-STK-101-003",
    "EQ-STK-101-004",
    "EQ-STK-101-005",
]
SELECTED_ASSET_IDS = ASSET_IDS[:2]
MISSING_ASSET_ID = "EQ-STK-101-005"
ASSET_NAMES = {
    "EQ-STK-101-001": "研发工作站",
    "EQ-STK-101-003": "便携校准平板",
    "EQ-STK-101-004": "网络分析仪",
    "EQ-STK-101-005": "移动投影设备",
}
SAMPLE_MODEL = ROOT / "examples/asset_download/sample-triangle.obj"
PACKAGE_ENDPOINT = "/api/assets/selected-package"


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
                    log_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                    log_tail = "\n".join(log_lines[-30:])
                    detail = f"\n服务日志尾部：\n{log_tail}" if log_tail else ""
                    raise RuntimeError(f"FastAPI 启动失败。{detail}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                log_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                log_tail = "\n".join(log_lines[-30:])
                detail = f"\n服务日志尾部：\n{log_tail}" if log_tail else ""
                raise RuntimeError(f"等待 FastAPI 启动超时。{detail}")
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _assert_package(archive_path: Path, sample_bytes: bytes) -> list[dict[str, object]]:
    with ZipFile(archive_path) as archive:
        bad_member = archive.testzip()
        if bad_member is not None:
            raise AssertionError(f"交付包中的 ZIP 项目损坏：{bad_member}")

        names = archive.namelist()
        if len(names) != 4 or names.count("资产清单.json") != 1:
            raise AssertionError(f"交付包项目数量或中文清单不正确：{names}")
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                raise AssertionError(f"交付包含有不安全的包内相对路径：{name}")

        manifest = json.loads(archive.read("资产清单.json"))
        if manifest.get("格式版本") != 1:
            raise AssertionError("资产清单格式版本不正确。")
        assets = manifest.get("资产列表")
        if not isinstance(assets, list):
            raise TypeError("资产清单缺少中文资产列表字段。")
        if [asset.get("资产编号") for asset in assets] != SELECTED_ASSET_IDS:
            raise AssertionError("资产清单没有按所选顺序列出两项资产。")
        unselected_asset_ids = set(ASSET_IDS) - set(SELECTED_ASSET_IDS)
        if any(
            unselected_id in name
            for unselected_id in unselected_asset_ids
            for name in names
        ):
            raise AssertionError("未选择的资产出现在交付包中。")

        verified_files: list[dict[str, object]] = []
        expected_file_types = {
            SELECTED_ASSET_IDS[0]: {"原文件", "关联模型"},
            SELECTED_ASSET_IDS[1]: {"原文件"},
        }
        payload_names: list[str] = []
        for asset in assets:
            asset_id = asset.get("资产编号")
            if asset.get("名称") != ASSET_NAMES[asset_id]:
                raise AssertionError(f"{asset_id} 的中文资产名称不正确。")
            files = asset.get("文件列表")
            if not isinstance(files, list):
                raise TypeError(f"{asset_id} 缺少中文文件列表字段。")
            if {entry.get("文件类型") for entry in files} != expected_file_types[asset_id]:
                raise AssertionError(f"{asset_id} 的中文文件类型清单不正确。")

            for entry in files:
                relative_path = entry.get("包内相对路径")
                filename = entry.get("文件名")
                file_type = entry.get("文件类型")
                if not isinstance(relative_path, str) or not isinstance(filename, str):
                    raise TypeError(f"{asset_id} 的中文文件路径或文件名字段无效。")
                if not relative_path.startswith(f"assets/asset-{asset_id}/"):
                    raise AssertionError(f"{asset_id} 的文件没有放入对应资产目录。")
                expected_folder = "原文件" if file_type == "原文件" else "关联文件"
                expected_path = f"assets/asset-{asset_id}/{expected_folder}/{filename}"
                if expected_path != relative_path:
                    raise AssertionError(f"{asset_id} 的包内相对路径与中文清单不匹配。")
                if relative_path not in names:
                    raise AssertionError(f"ZIP 缺少中文清单声明的文件：{relative_path}")
                data = archive.read(relative_path)
                if data != sample_bytes:
                    raise AssertionError(f"{asset_id} 的{file_type}字节与上传源文件不一致。")
                if entry.get("字节数") != len(data):
                    raise AssertionError(f"{asset_id} 的中文清单字节数不正确。")
                payload_names.append(relative_path)
                verified_files.append(
                    {
                        "asset_id": asset_id,
                        "file_type": file_type,
                        "archive_path": relative_path,
                        "filename": filename,
                        "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "content_utf8": data.decode("utf-8"),
                        "matches_uploaded_bytes": True,
                    }
                )

        if set(payload_names) != set(names) - {"资产清单.json"}:
            raise AssertionError("ZIP 文件项目与中文资产清单声明不一致。")
        if len(set(payload_names)) != 3:
            raise AssertionError("同名文件的包内路径发生覆盖。")
        same_name_files = [
            name for name in payload_names if PurePosixPath(name).name == SAMPLE_MODEL.name
        ]
        if len(same_name_files) != 3:
            raise AssertionError("两个原文件和一个关联模型的同名 OBJ 未全部保留。")
        return verified_files


def verify(output_dir: Path) -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")
    if not SAMPLE_MODEL.is_file():
        raise RuntimeError("缺少脱敏 OBJ 示例文件。")

    output_dir.mkdir(parents=True, exist_ok=True)
    screenshot_dir = output_dir / "screenshots"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    archive_path = output_dir / "downloaded-package.zip"
    report_path = output_dir / "verification.json"
    sample_bytes = SAMPLE_MODEL.read_bytes()
    package_responses: list[dict[str, object]] = []
    browser_errors: list[str] = []
    browser_console_errors: list[dict[str, str]] = []
    checks: list[str] = []
    verified_files: list[dict[str, object]] = []
    missing_original_audit: dict[str, object] = {}

    username = "selected-package-smoke-admin"
    password = secrets.token_urlsafe(32)
    users = {username: {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    with tempfile.TemporaryDirectory(prefix="selected-asset-package-", dir=output_dir) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "verification.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(users),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }

        with sync_playwright() as playwright:
            executable_path = (
                os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                or os.environ.get("SMOKE_CHROMIUM")
            )
            browser = playwright.chromium.launch(executable_path=executable_path)
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1050})
                page = context.new_page()
                page.set_default_timeout(20_000)

                def capture_response(response) -> None:
                    response_path = urlsplit(response.url).path
                    if response.status >= 500:
                        browser_errors.append(
                            f"HTTP {response.status} {response_path}"
                        )
                    if response_path == PACKAGE_ENDPOINT:
                        package_responses.append(
                            {
                                "method": response.request.method,
                                "status": response.status,
                                "content_type": response.headers.get("content-type", ""),
                            }
                        )

                def capture_console(message) -> None:
                    if message.type == "error":
                        browser_console_errors.append(
                            {
                                "text": message.text,
                                "url": message.location.get("url", ""),
                            }
                        )

                page.on("response", capture_response)
                page.on("console", capture_console)
                page.on("pageerror", lambda error: browser_errors.append(str(error)))
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill(username)
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    page.get_by_test_id("room-assets-tab").click()
                    inventory = page.locator(".room-assets-page")
                    expect(inventory.get_by_role("heading", name="房间设备清单")).to_be_visible()
                    inventory.get_by_label("选择房间").select_option(
                        label="STK-101 · 房间盘点演示间"
                    )
                    expect(inventory.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                    inventory.get_by_role("button", name="未借出", exact=True).click()

                    rows = inventory.locator(".asset-table tbody tr")
                    expect(rows).to_have_count(len(ASSET_IDS))
                    for asset_id in ASSET_IDS:
                        expect(rows.filter(has_text=asset_id)).to_be_visible()
                    checks.append("通过真实页面筛选 STK-101 未借出资产，并确认四项演示资产")

                    for asset_id in SELECTED_ASSET_IDS:
                        inventory.get_by_label(
                            f"上传或替换资产 {asset_id} 的原文件"
                        ).set_input_files(str(SAMPLE_MODEL))
                        expect(inventory.locator(".move-message[role='status']")).to_contain_text(
                            f"资产 {asset_id} 的原文件已上传：{SAMPLE_MODEL.name}"
                        )
                    checks.append("通过资产清单的原文件上传入口为两项资产上传同名 OBJ")

                    row = rows.filter(has_text=SELECTED_ASSET_IDS[0])
                    with page.expect_popup() as popup_info:
                        row.get_by_role("link", name="打开详情 ↗").click()
                    model_page = popup_info.value
                    expect(model_page.get_by_role("heading", name="三维模型")).to_be_visible()
                    model_page.get_by_label("选择模型文件").set_input_files(str(SAMPLE_MODEL))
                    model_page.get_by_role("button", name="导入模型", exact=True).click()
                    expect(
                        model_page.get_by_role("button", name="替换模型", exact=True)
                    ).to_be_visible(timeout=30_000)
                    model_page.close()
                    checks.append("通过资产详情页的模型导入入口上传关联 OBJ")

                    selection_boxes = inventory.locator(
                        'input[type="checkbox"][aria-label^="选择设备"]'
                    )
                    expect(selection_boxes).to_have_count(len(ASSET_IDS))
                    for asset_id in ASSET_IDS:
                        checkbox = inventory.get_by_label(
                            f"选择设备 {ASSET_NAMES[asset_id]}（{asset_id}）",
                            exact=True,
                        )
                        expect(checkbox).to_have_count(1)
                        if asset_id in SELECTED_ASSET_IDS:
                            checkbox.check()
                    expect(inventory.get_by_test_id("selected-asset-count")).to_contain_text(
                        "已选择 2 台资产"
                    )
                    for asset_id in set(ASSET_IDS) - set(SELECTED_ASSET_IDS):
                        checkbox = inventory.get_by_label(
                            f"选择设备 {ASSET_NAMES[asset_id]}（{asset_id}）",
                            exact=True,
                        )
                        if checkbox.is_checked():
                            raise AssertionError(f"未选择的资产 {asset_id} 被勾选。")
                    inventory.screenshot(path=str(screenshot_dir / "package-selection.png"))

                    with page.expect_download() as download_info:
                        inventory.get_by_role(
                            "button", name="下载所选交付包", exact=True
                        ).click()
                    download = download_info.value
                    if download.suggested_filename != "asset-selected-package.zip":
                        raise AssertionError("交付包下载文件名不符合预期。")
                    download.save_as(str(archive_path))
                    if download.failure() is not None:
                        raise AssertionError("交付包下载未能完成。")
                    expect(inventory.locator(".move-message[role='status']")).to_contain_text(
                        "已下载所选交付包：asset-selected-package.zip"
                    )
                    inventory.screenshot(
                        path=str(screenshot_dir / "package-download-success.png")
                    )
                    checks.append("从清单页面勾选两项资产并下载 ZIP 交付包")

                    if not package_responses or package_responses[-1]["status"] != 200:
                        raise AssertionError("交付包 API 未返回 HTTP 200。")
                    if package_responses[-1]["content_type"].split(";", 1)[0] != "application/zip":
                        raise AssertionError("交付包 API 的媒体类型不是 application/zip。")
                    if package_responses[-1]["method"] != "POST":
                        raise AssertionError("交付包 API 使用了非预期请求方法。")

                    verified_files = _assert_package(archive_path, sample_bytes)
                    with ZipFile(archive_path) as archive:
                        extracted_manifest = json.loads(archive.read("资产清单.json"))
                        archive_members = archive.namelist()
                    checks.extend(
                        [
                            "解压核对原文件和关联模型字节、中文清单及包内相对路径",
                            "确认三个同名 OBJ 文件都被保留，未选择的资产未进入交付包",
                        ]
                    )

                    for asset_id in ASSET_IDS:
                        checkbox = inventory.get_by_label(
                            f"选择设备 {ASSET_NAMES[asset_id]}（{asset_id}）",
                            exact=True,
                        )
                        should_be_checked = asset_id == MISSING_ASSET_ID
                        if should_be_checked and not checkbox.is_checked():
                            checkbox.check()
                        elif not should_be_checked and checkbox.is_checked():
                            checkbox.uncheck()
                    expect(inventory.get_by_test_id("selected-asset-count")).to_contain_text(
                        "已选择 1 台资产"
                    )
                    with page.expect_response(
                        lambda response: urlsplit(response.url).path == PACKAGE_ENDPOINT
                    ) as missing_response_info:
                        inventory.get_by_role(
                            "button", name="下载所选交付包", exact=True
                        ).click()
                    missing_response = missing_response_info.value
                    if missing_response.status != 409:
                        raise AssertionError("缺少原文件时交付包 API 未返回 HTTP 409。")
                    missing_detail = missing_response.json().get("detail", {})
                    missing_file_items = missing_detail.get("missing_files", [])
                    matching_missing_items = [
                        item
                        for item in missing_file_items
                        if item.get("asset_id") == MISSING_ASSET_ID
                        and item.get("file_type") == "原文件"
                    ]
                    if len(matching_missing_items) != 1:
                        raise AssertionError("缺失原文件 API 响应未提供唯一、可审计的资产记录。")
                    missing_original_audit = {
                        "http_status": missing_response.status,
                        "message": missing_detail.get("message", ""),
                        "missing_file": matching_missing_items[0],
                    }
                    alert = inventory.get_by_role("alert")
                    expect(alert).to_contain_text(ASSET_NAMES[MISSING_ASSET_ID])
                    expect(alert).to_contain_text(MISSING_ASSET_ID)
                    expect(alert).to_contain_text("原文件")
                    expect(alert).to_contain_text("尚未登记原文件")
                    inventory.screenshot(path=str(screenshot_dir / "missing-original-error.png"))
                    checks.append("缺少原文件时 UI 显示资产名称、编号、文件类型和缺失原因")
                    unexpected_console_errors = [
                        error
                        for error in browser_console_errors
                        if not (
                            error["text"]
                            == "Failed to load resource: the server responded with a status of 409 (Conflict)"
                            and urlsplit(error["url"]).path == PACKAGE_ENDPOINT
                            and any(
                                response["method"] == "POST" and response["status"] == 409
                                for response in package_responses
                            )
                        )
                    ]
                    if browser_errors or unexpected_console_errors:
                        raise AssertionError(
                            "浏览器运行期间出现意外 console.error、pageerror 或 HTTP 5xx："
                            + "；".join(
                                [*browser_errors]
                                + [error["text"] for error in unexpected_console_errors]
                            )
                        )
                    checks.append("浏览器运行期间无意外 console.error、pageerror 或 HTTP 5xx")
                    context.close()
                browser.close()
            finally:
                if browser.is_connected():
                    browser.close()

        log_path = work_dir / "app.log"
        if log_path.exists():
            log_path.unlink()

    result: dict[str, object] = {
        "verified_at": datetime.now(UTC).isoformat(),
        "status": "passed",
        "application": "FastAPI with production-built Vue frontend",
        "room_code": ROOM_CODE,
        "checks": checks,
        "selected_package_api": package_responses,
        "archive_members": archive_members,
        "extracted_manifest": extracted_manifest,
        "verified_files": verified_files,
        "same_name_file_audit": {
            "filename": SAMPLE_MODEL.name,
            "count": 3,
            "distinct_archive_paths": 3,
            "no_overwrite": True,
        },
        "missing_original_audit": missing_original_audit,
        "screenshots": [
            "screenshots/package-selection.png",
            "screenshots/package-download-success.png",
            "screenshots/missing-original-error.png",
        ],
        "privacy": "Only synthetic demo asset data, package checks, and sanitized screenshots retained; no account, password, service URL, absolute path, or service log retained",
    }
    report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    tmp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    output_dir = tmp_root / "selected-asset-package"
    result = verify(output_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
