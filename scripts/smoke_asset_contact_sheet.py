#!/usr/bin/env python3
"""用真实浏览器验证设备联系表、模型预览及原文件下载回归。"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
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
from urllib.parse import urlsplit
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
ROOM_CODE = "STK-101"
ASSETS = (
    ("EQ-STK-101-001", "研发工作站"),
    ("EQ-STK-101-002", "热成像巡检仪"),
    ("EQ-STK-101-003", "便携校准平板"),
    ("EQ-STK-101-004", "网络分析仪"),
    ("EQ-STK-101-005", "移动投影设备"),
)
WORKSTATION_ID, CAMERA_ID = ASSETS[0][0], ASSETS[1][0]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
SVG_NAMESPACE = {"svg": "http://www.w3.org/2000/svg"}


@contextmanager
def running_app(env: dict[str, str], log_path: Path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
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
                        "FastAPI 启动失败："
                        + log_path.read_text(encoding="utf-8")[-3000:]
                    )
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    pass
                time.sleep(0.2)
            else:
                raise TimeoutError(
                    "等待 FastAPI 启动超时："
                    + log_path.read_text(encoding="utf-8")[-3000:]
                )
            yield base_url
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def attach_browser_monitors(context, failures: dict[str, list[str]]) -> None:
    context.route("**/favicon.ico", lambda route: route.fulfill(status=204))

    def watch_page(page) -> None:
        page.on(
            "console",
            lambda message: failures["console_errors"].append(
                f"{message.text} ({message.location.get('url', '')}:"
                f"{message.location.get('lineNumber', 0)}:"
                f"{message.location.get('columnNumber', 0)})"
            )
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))

    context.on("page", watch_page)
    context.on(
        "response",
        lambda response: (
            failures["server_errors"].append(
                f"{response.status} {response.request.method} {response.url}"
            )
            if response.status >= 400
            else None
        ),
    )


def read_preview_png(context, image) -> tuple[bytes, dict[str, int]]:
    image.wait_for(state="visible")
    decoded = image.evaluate(
        """async (element) => {
          await element.decode();
          return {
            src: element.currentSrc,
            width: element.naturalWidth,
            height: element.naturalHeight,
          };
        }"""
    )
    assert decoded["width"] > 0 and decoded["height"] > 0, "预览图没有有效尺寸。"
    response = context.request.get(decoded["src"])
    assert response.status == 200, f"读取预览图返回 HTTP {response.status}。"
    assert response.headers.get("content-type", "").startswith("image/png"), (
        "预览图不是 PNG。"
    )
    content = response.body()
    assert len(content) > 100 and content.startswith(PNG_SIGNATURE), (
        "预览图不是有效的非空 PNG。"
    )
    return content, {
        "width": decoded["width"],
        "height": decoded["height"],
        "bytes": len(content),
    }


def upload_model(page, base_url: str, asset_id: str, model_path: Path) -> dict:
    page.goto(f"{base_url}/assets/{asset_id}")
    form = page.locator("#asset-model-form")
    form.locator('input[type="file"]').set_input_files(str(model_path))
    with (
        page.expect_navigation(wait_until="load"),
        page.expect_response(
            lambda response: (
                response.request.method == "PUT"
                and urlsplit(response.url).path == f"/api/assets/{asset_id}/model"
            )
        ) as uploaded,
    ):
        form.get_by_role("button", name=re.compile(r"^(?:导入模型|替换模型)$")).click()
    response = uploaded.value
    assert response.status == 200, f"{asset_id} 模型上传返回 HTTP {response.status}。"
    detail = page.context.request.get(f"{base_url}/api/assets/{asset_id}")
    assert detail.status == 200, f"{asset_id} 上传后读取资产返回 HTTP {detail.status}。"
    model = detail.json()["model_preview"]
    assert model is not None, f"{asset_id} 上传后缺少模型元信息。"
    assert model["filename"] == model_path.name, (
        f"{asset_id} 上传后的模型文件名不匹配。"
    )
    return model


def verify_svg(svg_path: Path, thumbnail: bytes) -> dict[str, int]:
    root = ElementTree.fromstring(svg_path.read_bytes())
    assert root.tag == "{http://www.w3.org/2000/svg}svg", "下载文件不是 SVG。"
    assert not root.findall(".//svg:script", SVG_NAMESPACE), "SVG 不应包含脚本。"
    assert not root.findall(".//svg:foreignObject", SVG_NAMESPACE), (
        "SVG 不应包含外部 HTML。"
    )
    assert float(root.attrib["width"]) > 0 and float(root.attrib["height"]) > 0
    header = " ".join(
        "".join(text.itertext()) for text in root.findall("svg:text", SVG_NAMESPACE)
    )
    assert ROOM_CODE in header and "5 台设备" in header, "SVG 标题缺少房间或设备数量。"
    groups = root.findall("svg:g", SVG_NAMESPACE)
    assert len(groups) == len(ASSETS), "SVG 设备数与全选清单不一致。"
    image_count = 0
    placeholder_count = 0
    for group, (asset_id, name) in zip(groups, ASSETS, strict=True):
        title = group.find("svg:title", SVG_NAMESPACE)
        assert title is not None and title.text == f"{name} · {asset_id}", (
            f"{asset_id} SVG 标题不匹配。"
        )
        texts = [
            "".join(text.itertext())
            for text in group.findall("svg:text", SVG_NAMESPACE)
        ]
        images = group.findall("svg:image", SVG_NAMESPACE)
        if asset_id == WORKSTATION_ID:
            assert texts == [name, asset_id], f"{asset_id} SVG 名称或编号不匹配。"
            assert len(images) == 1, "OBJ 卡片缺少内嵌缩略图。"
            source = images[0].attrib["href"]
            assert source.startswith("data:image/png;base64,"), (
                "SVG 缩略图依赖外部地址。"
            )
            embedded = base64.b64decode(source.split(",", 1)[1], validate=True)
            assert embedded == thumbnail, "SVG 内嵌 PNG 与清单缩略图字节不一致。"
            image_count += 1
        else:
            assert not images, f"{asset_id} 没有预览，不应导出图像。"
            assert texts == ["暂无预览图", name, asset_id], (
                f"{asset_id} SVG 回退信息不完整。"
            )
            placeholder_count += 1
    assert len(root.findall(".//svg:image", SVG_NAMESPACE)) == image_count
    return {
        "cards": len(groups),
        "embedded_pngs": image_count,
        "placeholders": placeholder_count,
    }


def verify_offline_svg(browser, svg_path: Path, failures: dict[str, list[str]]) -> None:
    offline = browser.new_context(offline=True, service_workers="block")
    attach_browser_monitors(offline, failures)
    external_requests: list[str] = []
    offline.on(
        "request",
        lambda request: (
            external_requests.append(request.url)
            if urlsplit(request.url).scheme not in {"file", "data"}
            else None
        ),
    )
    try:
        page = offline.new_page()
        page.goto(svg_path.as_uri())
        document = page.evaluate(
            """async () => {
              await document.fonts.ready;
              const root = document.documentElement;
              const bounds = root.viewBox.baseVal;
              const images = await Promise.all(Array.from(root.querySelectorAll('image')).map(async (element) => {
                const image = new Image();
                image.src = element.getAttribute('href');
                await image.decode();
                return image.naturalWidth > 0 && image.naturalHeight > 0;
              }));
              const textsVisible = Array.from(root.querySelectorAll('text')).every((element) => {
                const box = element.getBBox();
                return box.width > 0 && box.height > 0 && box.x >= 0 && box.y >= 0
                  && box.x + box.width <= bounds.width && box.y + box.height <= bounds.height;
              });
              return {
                valid: root.localName === 'svg' && !document.querySelector('parsererror'),
                images,
                textsVisible,
              };
            }"""
        )
        assert document["valid"], "离线 SVG 无法解析。"
        assert document["images"] == [True], "离线 SVG 内嵌 PNG 无法解码。"
        assert document["textsVisible"], "离线 SVG 文本不可见或被画布裁切。"
        assert not external_requests, "离线 SVG 发起了外部网络请求。"
    finally:
        offline.close()


def verify_original_file(page, work_dir: Path, source: Path) -> dict[str, object]:
    from playwright.sync_api import expect

    row = page.locator(".asset-table tbody tr").filter(has_text=WORKSTATION_ID)
    with page.expect_response(
        lambda response: (
            response.request.method == "PUT"
            and urlsplit(response.url).path
            == f"/api/assets/{WORKSTATION_ID}/original-file"
        )
    ) as uploaded:
        row.get_by_label(f"上传或替换资产 {WORKSTATION_ID} 的原文件").set_input_files(
            str(source)
        )
    response = uploaded.value
    assert response.status == 200, f"原文件上传返回 HTTP {response.status}。"
    original = response.json()
    assert (
        original["asset_id"] == WORKSTATION_ID and original["file_name"] == source.name
    )
    assert original["size"] == source.stat().st_size
    expect(
        page.get_by_role("status").filter(
            has_text=f"资产 {WORKSTATION_ID} 的原文件已上传"
        )
    ).to_be_visible()
    with (
        page.expect_response(
            lambda response: (
                response.request.method == "GET"
                and urlsplit(response.url).path
                == f"/api/assets/{WORKSTATION_ID}/original-file"
            )
        ) as downloaded_response,
        page.expect_download() as downloaded,
    ):
        row.get_by_role("button", name="下载原文件", exact=True).click()
    assert downloaded_response.value.status == 200, "下载原文件失败。"
    download = downloaded.value
    assert download.suggested_filename == source.name, "下载原文件名被更改。"
    destination = work_dir / "downloaded-original.obj"
    download.save_as(str(destination))
    assert download.failure() is None, "原文件下载未完成。"
    content = destination.read_bytes()
    assert content == source.read_bytes(), "下载结果与上传原文件字节不一致。"
    assert not content.startswith(PNG_SIGNATURE), "原文件下载不应返回预览缩略图。"
    return {
        "asset_id": WORKSTATION_ID,
        "filename": source.name,
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "matches_source_bytes": True,
    }


def verify(static_dir: Path, chromium: Path | None) -> dict[str, object]:
    from playwright.sync_api import expect, sync_playwright

    assert (static_dir / "index.html").is_file(), (
        "缺少前端生产构建；请先运行 cd frontend && env -u GITHUB_ACTIONS npm run build，"
        "或用 --static-dir / SMOKE_STATIC_DIR 指定已有构建。"
    )
    if chromium is not None and not chromium.is_file():
        raise RuntimeError("指定的 Chromium 不存在；请使用已安装的浏览器可执行文件。")
    workstation_model = ROOT / "backend/sample_data/models/workstation.obj"
    camera_model = ROOT / "backend/sample_data/models/camera.ply"
    for model_path in (workstation_model, camera_model):
        assert model_path.is_file(), f"缺少烟测模型文件：{model_path.name}"

    username = "asset-contact-sheet-smoke-admin"
    password = secrets.token_urlsafe(32)
    failures: dict[str, list[str]] = {
        "console_errors": [],
        "page_errors": [],
        "server_errors": [],
    }
    checks: list[str] = []
    with tempfile.TemporaryDirectory(
        prefix="asset-contact-sheet-", dir=tempfile.gettempdir()
    ) as temporary:
        work_dir = Path(temporary)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "contact-sheet.sqlite3"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
                {username: {"password": password, "role": "admin"}}
            ),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(static_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        with (
            running_app(env, work_dir / "app.log") as base_url,
            sync_playwright() as playwright,
        ):
            browser = playwright.chromium.launch(
                executable_path=str(chromium) if chromium else None
            )
            try:
                context = browser.new_context(
                    accept_downloads=True, viewport={"width": 1440, "height": 1100}
                )
                context.set_default_timeout(15_000)
                attach_browser_monitors(context, failures)
                page = context.new_page()
                page.goto(f"{base_url}/auth/login?next=/")
                page.get_by_label("账号").fill(username)
                page.get_by_label("密码").fill(password)
                page.get_by_role("button", name="登录", exact=True).click()
                expect(page).to_have_url(base_url + "/")

                workstation = upload_model(
                    page, base_url, WORKSTATION_ID, workstation_model
                )
                expect(page.locator("#asset-model-preview")).to_contain_text(
                    "workstation.obj"
                )
                read_preview_png(context, page.locator("#asset-model-preview img"))
                camera = upload_model(page, base_url, CAMERA_ID, camera_model)
                assert camera["preview_url"] is None and camera["thumbnail_url"] is None
                expect(page.locator("#asset-model-preview")).to_contain_text(
                    "暂不支持预览"
                )
                checks.append("real_form_obj_and_unsupported_ply_uploads")

                page.goto(base_url + "/")
                page.get_by_test_id("room-assets-tab").click()
                page.get_by_label("选择房间").select_option(
                    label=f"{ROOM_CODE} · 房间盘点演示间"
                )
                rows = page.locator(".asset-table tbody tr")
                expect(rows).to_have_count(len(ASSETS))
                sheet = page.get_by_test_id("asset-contact-sheet")
                cards = sheet.locator(".contact-sheet-card")
                download_button = page.get_by_test_id("download-asset-contact-sheet")
                select_visible = page.get_by_test_id(
                    "select-visible-contact-sheet-assets"
                )
                expect(download_button).to_be_disabled()
                expect(cards).to_have_count(0)
                select_visible.click()
                expect(cards).to_have_count(len(ASSETS))
                expect(download_button).to_be_enabled()
                for asset_id, name in ASSETS:
                    expect(
                        page.get_by_test_id(f"asset-contact-sheet-select-{asset_id}")
                    ).to_be_checked()
                    expect(
                        rows.filter(has_text=asset_id).locator(".asset-name")
                    ).to_have_text(name)
                expect(
                    page.get_by_label("选择当前可见设备", exact=True)
                ).not_to_be_checked()
                expect(
                    page.get_by_role("button", name="下载所选原文件", exact=True)
                ).to_be_disabled()
                select_visible.click()
                expect(cards).to_have_count(0)
                expect(download_button).to_be_disabled()
                select_visible.click()
                expect(cards).to_have_count(len(ASSETS))
                checks.append(
                    "bulk_select_and_deselect_all_five_visible_assets_including_fallbacks"
                )

                workstation_card = cards.filter(has_text=WORKSTATION_ID)
                expect(workstation_card.locator("strong")).to_have_text(ASSETS[0][1])
                expect(workstation_card.locator(".model-metadata")).to_contain_text(
                    "workstation.obj"
                )
                expect(workstation_card.locator(".model-metadata")).to_contain_text(
                    "OBJ"
                )
                expect(workstation_card.locator(".model-metadata")).to_contain_text(
                    f"三角形 {workstation['triangle_count']:,}"
                )
                thumbnail, thumbnail_info = read_preview_png(
                    context, workstation_card.locator("img")
                )
                list_thumbnail, _ = read_preview_png(
                    context,
                    rows.filter(has_text=WORKSTATION_ID).locator(
                        ".asset-model-preview img"
                    ),
                )
                assert thumbnail == list_thumbnail, "联系表缩略图与清单缩略图不对应。"
                for asset_id, name in ASSETS[1:]:
                    card = cards.filter(has_text=asset_id)
                    expect(card.locator("strong")).to_have_text(name)
                    expect(card.locator("img")).to_have_count(0)
                    expect(card.locator(".model-preview-link")).to_have_count(0)
                    if asset_id == CAMERA_ID:
                        expect(card.locator(".model-metadata")).to_contain_text(
                            "camera.ply"
                        )
                        expect(card.locator(".model-metadata")).to_contain_text("PLY")
                        expect(card.locator(".thumbnail-placeholder")).to_contain_text(
                            "暂不支持预览"
                        )
                    else:
                        expect(card.locator(".model-metadata")).to_have_count(0)
                        expect(card.locator(".thumbnail-placeholder")).to_contain_text(
                            "尚未上传模型文件"
                        )
                checks.append(
                    "obj_thumbnail_metadata_and_ply_or_missing_model_placeholders"
                )

                preview_link = workstation_card.locator(".model-preview-link")
                expect(preview_link).to_have_attribute(
                    "href", workstation["preview_url"]
                )
                with page.expect_popup() as opened:
                    preview_link.click()
                preview = opened.value
                try:
                    preview.wait_for_url(base_url + workstation["preview_url"])
                    read_preview_png(context, preview.locator("img"))
                finally:
                    preview.close()
                checks.append("model_preview_link_opens_valid_png")

                for asset_id, _ in ASSETS:
                    detail_link = cards.filter(has_text=asset_id).locator(
                        ".asset-detail-link"
                    )
                    expect(detail_link).to_have_attribute("href", f"/assets/{asset_id}")
                    with page.expect_popup() as opened:
                        detail_link.click()
                    detail = opened.value
                    try:
                        detail.wait_for_url(f"{base_url}/assets/{asset_id}")
                        expect(detail.locator("#asset-model-form")).to_be_visible()
                        expect(detail.locator("body")).to_contain_text(asset_id)
                    finally:
                        detail.close()
                checks.append(
                    "all_five_contact_sheet_detail_links_open_matching_assets"
                )

                with page.expect_download() as downloaded:
                    download_button.click()
                download = downloaded.value
                assert download.suggested_filename == "设备联系表.svg", (
                    "联系表下载文件名不正确。"
                )
                svg_path = work_dir / "contact-sheet.svg"
                download.save_as(str(svg_path))
                assert download.failure() is None, "联系表下载未完成。"
                svg_info = verify_svg(svg_path, thumbnail)
                checks.append(
                    "svg_contains_all_cards_embedded_png_and_four_placeholders"
                )
                verify_offline_svg(browser, svg_path, failures)
                checks.append(
                    "svg_renders_offline_with_visible_text_and_zero_external_requests"
                )

                original_info = verify_original_file(page, work_dir, workstation_model)
                checks.append("original_file_upload_and_download_match_source_bytes")
                context.close()
            finally:
                browser.close()

    problems = [f"{name}: {items}" for name, items in failures.items() if items]
    assert not problems, "浏览器错误或服务端 5xx：" + "；".join(problems)
    checks.append("zero_console_page_and_server_errors")
    return {
        "status": "passed",
        "verified_at": datetime.now(UTC).isoformat(),
        "application": "FastAPI with production-built Vue frontend",
        "room_code": ROOM_CODE,
        "assets": [asset_id for asset_id, _ in ASSETS],
        "checks": checks,
        "thumbnail": thumbnail_info,
        "svg": {**svg_info, "offline_external_requests": 0},
        "original_file": original_info,
        "browser_errors": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--static-dir",
        type=Path,
        default=os.environ.get("SMOKE_STATIC_DIR") or ROOT / "frontend/dist",
        help="已有前端构建目录（默认使用 SMOKE_STATIC_DIR 或 frontend/dist）",
    )
    parser.add_argument(
        "--chromium",
        type=Path,
        default=os.environ.get("SMOKE_CHROMIUM")
        or os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
        help="已安装的 Chromium（默认使用 SMOKE_CHROMIUM、PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH 或 Playwright 缓存）",
    )
    args = parser.parse_args(argv)
    try:
        result = verify(
            args.static_dir.resolve(),
            args.chromium.resolve() if args.chromium else None,
        )
    except ImportError as error:
        print(
            f"缺少 Python 依赖（{error}）；请安装 backend/requirements.txt 和 playwright，复用已安装的 Chromium。",
            file=sys.stderr,
        )
        return 1
    except Exception:
        LOGGER.exception("设备联系表真实浏览器烟测失败")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
