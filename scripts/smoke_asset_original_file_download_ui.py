#!/usr/bin/env python3
"""用真实浏览器验证资产原文件上传及批量 ZIP 下载。"""

from __future__ import annotations

import csv
import io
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
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ROOM_CODE = "STK-101"
ASSET_IDS = [f"EQ-STK-101-{suffix:03d}" for suffix in range(1, 6)]
SAMPLE_FILES = {
    "obj": ROOT / "examples/asset_download/sample-triangle.obj",
    "stl": ROOT / "examples/asset_download/sample-triangle.stl",
    "gltf": ROOT / "examples/asset_download/sample-triangle.gltf",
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
                    raise RuntimeError("FastAPI 启动失败，请检查本地依赖和临时运行日志。")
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


def verify(output_path: Path) -> dict:
    from playwright.sync_api import expect, sync_playwright

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise RuntimeError("请先在 frontend 目录运行 npm ci 与 npm run build。")
    missing_samples = [path.name for path in SAMPLE_FILES.values() if not path.is_file()]
    if missing_samples:
        raise RuntimeError(f"缺少脱敏示例文件：{', '.join(missing_samples)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temp_parent.mkdir(parents=True, exist_ok=True)
    password = secrets.token_urlsafe(32)
    users = {"original-file-smoke-admin": {"password": password, "role": "admin"}}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    checks: list[str] = []
    batch_responses: list[dict[str, str | int]] = []
    exported_files: list[dict[str, str | int | bool]] = []
    with tempfile.TemporaryDirectory(
        prefix="asset-original-download-", dir=temp_parent
    ) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "demo.sqlite3"),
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
                page.set_default_timeout(15_000)

                def record_batch_response(response) -> None:
                    parsed_url = urlsplit(response.url)
                    if parsed_url.path == "/api/assets/original-files/batch-download":
                        batch_responses.append(
                            {
                                "method": response.request.method,
                                "status": response.status,
                                "exported_count": int(response.headers.get("x-exported-count", "0")),
                                "missing_asset_ids": response.headers.get("x-missing-asset-ids", ""),
                            }
                        )

                page.on("response", record_batch_response)
                with running_app(port, env, work_dir / "app.log") as base_url:
                    page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                    page.get_by_label("账号").fill("original-file-smoke-admin")
                    page.get_by_label("密码").fill(password)
                    page.get_by_role("button", name="登录", exact=True).click()
                    expect(page).to_have_url(base_url + "/")

                    page.get_by_test_id("room-assets-tab").click()
                    expect(page.get_by_role("heading", name="房间设备清单")).to_be_visible()

                    inventory = page.locator(".room-assets-page")
                    inventory.get_by_label("选择房间").select_option(
                        label="STK-101 · 房间盘点演示间"
                    )
                    expect(inventory.locator(".selected-room-line")).to_contain_text(ROOM_CODE)
                    rows = inventory.locator(".asset-table tbody tr")
                    expect(rows).to_have_count(len(ASSET_IDS))
                    for asset_id in ASSET_IDS:
                        expect(rows.filter(has_text=asset_id)).to_be_visible()
                    checks.append("真实浏览器打开脱敏示例 STK-101 房间设备清单，并确认五项资产")

                    download_button = page.get_by_role("button", name="下载所选原文件", exact=True)
                    expect(download_button).to_be_disabled()
                    empty_response = page.request.post(
                        f"{base_url}/api/assets/original-files/batch-download",
                        data=json.dumps({"asset_ids": []}),
                        headers={"Content-Type": "application/json"},
                    )
                    if empty_response.status != 400 or "请至少选择一项资产" not in empty_response.json()["detail"]:
                        raise AssertionError("空选择未被真实 API 拒绝。")
                    checks.append("空选择时界面禁用下载，真实 API 返回 HTTP 400")

                    uploads = [
                        (ASSET_IDS[0], SAMPLE_FILES["obj"]),
                        (ASSET_IDS[1], SAMPLE_FILES["obj"]),
                        (ASSET_IDS[2], SAMPLE_FILES["stl"]),
                        (ASSET_IDS[3], SAMPLE_FILES["gltf"]),
                    ]
                    for asset_id, sample_path in uploads:
                        page.get_by_label(f"上传或替换资产 {asset_id} 的原文件").set_input_files(
                            str(sample_path)
                        )
                        expect(page.get_by_role("status")).to_contain_text(
                            f"资产 {asset_id} 的原文件已上传：{sample_path.name}"
                        )
                    checks.append("通过资产清单上传 OBJ、STL、glTF 脱敏原文件，并为两项资产上传同名 OBJ")

                    selection_checkboxes = inventory.locator(
                        'input[type="checkbox"][aria-label^="选择设备"]'
                    )
                    expect(selection_checkboxes).to_have_count(len(ASSET_IDS))
                    for index, asset_id in enumerate(ASSET_IDS):
                        checkbox = selection_checkboxes.nth(index)
                        if asset_id not in checkbox.get_attribute("aria-label"):
                            raise AssertionError(f"资产选择框顺序与预期不符：{asset_id}")
                        checkbox.check()
                    expect(inventory.get_by_text("已选择 5 台", exact=True)).to_be_visible()
                    archive_path = work_dir / "downloaded-originals.zip"
                    with page.expect_download() as download_info:
                        download_button.click()
                    download = download_info.value
                    download.save_as(str(archive_path))
                    status = page.get_by_role("status")
                    expect(status).to_contain_text("批量下载完成，共导出 4 个文件")
                    expect(status).to_contain_text(f"未导出的资产编号：{ASSET_IDS[4]}")
                    checks.append("勾选五项资产后由界面触发 ZIP 下载，并提示未上传原文件的资产编号")

                    if not batch_responses:
                        raise AssertionError("浏览器未请求批量下载 API。")
                    batch_response = batch_responses[-1]
                    if batch_response["status"] != 200 or batch_response["exported_count"] != 4:
                        raise AssertionError(f"批量下载 API 响应不符合预期：{batch_response}")
                    if batch_response["missing_asset_ids"] != ASSET_IDS[4]:
                        raise AssertionError("批量下载 API 未返回缺失资产编号。")

                    with ZipFile(archive_path) as archive:
                        archive_names = archive.namelist()
                        if len(archive_names) != 5 or "导出说明.csv" not in archive_names:
                            raise AssertionError(f"ZIP 项目不符合预期：{archive_names}")
                        expected = {
                            ASSET_IDS[0]: (SAMPLE_FILES["obj"], ".obj"),
                            ASSET_IDS[1]: (SAMPLE_FILES["obj"], ".obj"),
                            ASSET_IDS[2]: (SAMPLE_FILES["stl"], ".stl"),
                            ASSET_IDS[3]: (SAMPLE_FILES["gltf"], ".gltf"),
                        }
                        matched_archive_names: list[str] = []
                        for asset_id, (sample_path, extension) in expected.items():
                            matches = [
                                name
                                for name in archive_names
                                if name.endswith(f"-{asset_id}-{sample_path.name}")
                            ]
                            if len(matches) != 1:
                                raise AssertionError(f"{asset_id} 的 ZIP 文件名不符合预期：{matches}")
                            archive_name = matches[0]
                            raw_data = archive.read(archive_name)
                            source_data = sample_path.read_bytes()
                            if not archive_name.endswith(extension) or raw_data != source_data:
                                raise AssertionError(f"{asset_id} 的扩展名或原始字节不匹配。")
                            if raw_data.startswith(b"\x89PNG\r\n\x1a\n"):
                                raise AssertionError(f"{asset_id} 导出了 PNG 预览缩略图，而非原文件。")
                            if extension == ".gltf":
                                model = json.loads(raw_data)
                                if model.get("asset", {}).get("version") != "2.0":
                                    raise AssertionError("glTF 样例格式版本不正确。")
                            elif not raw_data.startswith(b"o SampleTriangle\n") and extension == ".obj":
                                raise AssertionError("OBJ 原文件内容格式不正确。")
                            elif b"solid SampleTriangle" not in raw_data and extension == ".stl":
                                raise AssertionError("STL 原文件内容格式不正确。")
                            matched_archive_names.append(archive_name)
                            exported_files.append(
                                {
                                    "asset_id": asset_id,
                                    "archive_name": archive_name,
                                    "format": extension[1:],
                                    "bytes": len(raw_data),
                                    "matches_source_bytes": True,
                                    "not_preview_thumbnail": True,
                                }
                            )

                        if len(set(matched_archive_names)) != len(matched_archive_names):
                            raise AssertionError("同名原文件在 ZIP 中发生覆盖。")
                        duplicate_obj_names = [
                            name
                            for name in matched_archive_names
                            if name.endswith("-sample-triangle.obj")
                        ]
                        if len(duplicate_obj_names) != 2:
                            raise AssertionError("未能验证两个同名 OBJ 原文件均被保留。")

                        report_rows = list(
                            csv.DictReader(
                                io.StringIO(
                                    archive.read("导出说明.csv").decode("utf-8-sig")
                                )
                            )
                        )
                        expected_columns = [
                            "资产编号",
                            "资产名称",
                            "标签",
                            "来源/房间",
                            "详情链接",
                            "归档文件名",
                            "导出状态",
                        ]
                        if not report_rows or list(report_rows[0]) != expected_columns:
                            raise AssertionError("导出说明 CSV 列不符合当前清单契约。")
                        report = {row["资产编号"]: row for row in report_rows}
                        if report.get(ASSET_IDS[4], {}).get("导出状态") != "尚未上传原文件":
                            raise AssertionError("导出说明 CSV 未列出缺失原文件。")
                        if any(
                            report.get(asset_id, {}).get("导出状态") != "已导出"
                            for asset_id in expected
                        ):
                            raise AssertionError("导出说明 CSV 未列出所有已导出原文件。")

                    checks.append("解压核对 OBJ/STL/glTF 文件名、格式及原始字节，确认不是 PNG 缩略图")
                    checks.append("导出说明 CSV 列出缺失资产，两个同名 OBJ 均保留且文件名不冲突")
                context.close()
            finally:
                browser.close()

    result = {
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "room_code": ROOM_CODE,
        "checks": checks,
        "batch_download_api": batch_responses[-1],
        "exported_files": exported_files,
    }
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output_path = args.output
    if output_path is None:
        temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
        output_path = temp_parent / "asset-original-file-download" / "verification.json"
    result = verify(output_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
