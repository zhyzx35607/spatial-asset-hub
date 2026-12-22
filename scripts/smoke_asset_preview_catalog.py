#!/usr/bin/env python3
"""用现有 Chromium 验证真实 HTML 目录下载、离线搜索及原文件完整性。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PATH = ROOT / "examples" / "asset_contact_sheet" / "assets.json"


def _load_example():
    example = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    assets = example["assets"]
    asset_ids = [asset["asset_id"] for asset in assets]
    if len(assets) != 3 or len(set(asset_ids)) != 3 or sum(asset["preview"] is not None for asset in assets) != 2:
        raise ValueError("合成示例必须包含三项不同资产、两张图片和一项缺图。")
    return example


def _sanitize(value, sensitive):
    if isinstance(value, str):
        for entry in sensitive:
            value = value.replace(entry, "[redacted]")
        value = re.sub(r"(?:https?|wss?)://(?:localhost|127(?:\.\d+){3}|\[::1\])(?::\d+)?", "[local-app]", value)
        value = re.sub(r"\b127(?:\.\d+){3}\b|\blocalhost\b|\[::1\]", "[loopback]", value)
        return re.sub(r"data:image/[^;\s]+;base64,[A-Za-z0-9+/=]+", "[embedded-image]", value)
    if isinstance(value, list):
        return [_sanitize(entry, sensitive) for entry in value]
    if isinstance(value, dict):
        return {key: _sanitize(entry, sensitive) for key, entry in value.items()}
    return value


def _prepare_images(work_dir, assets):
    from PIL import Image, ImageDraw

    fixtures = {}
    for asset in assets:
        preview = asset["preview"]
        if preview is None:
            continue
        size = tuple(preview["size"])
        image = Image.new("RGB", size, tuple(preview["background_rgb"]))
        ImageDraw.Draw(image).rectangle((15, 20, size[0] - 15, size[1] // 2), fill=tuple(preview["foreground_rgb"]))
        path = work_dir / preview["filename"]
        image.save(path)
        fixtures[asset["asset_id"]] = path
    return fixtures


def _download(page, button, destination, filename):
    with page.expect_download() as pending:
        button.click()
    download = pending.value
    if download.failure() or download.suggested_filename != filename:
        raise AssertionError(f"下载失败或文件名错误：{filename}。")
    download.save_as(str(destination))
    return destination.read_bytes()


def _verify_offline(browser, catalog, output_dir, assets, thumbnails, selected_ids, room_code, failures):
    from playwright.sync_api import expect
    from smoke_scene_asset_gallery import _attach_browser_monitors

    first_image_id, second_image_id = thumbnails
    with browser.new_context(offline=True, service_workers="block", viewport={"width": 1440, "height": 1000}) as context:
        _attach_browser_monitors(context, failures)

        def watch_request(request):
            if urlsplit(request.url).scheme not in {"file", "data", "about"}:
                failures["offline_network_requests"].append(f"{request.method} {request.url}")

        context.on("request", watch_request)
        context.route(re.compile(r"^(?:https?|wss?)://"), lambda route: route.abort())
        page = context.new_page()
        page.goto(catalog.as_uri(), wait_until="load")
        if page.evaluate("navigator.onLine"):
            raise AssertionError("HTML 目录浏览上下文并未真正禁网。")
        expect(page.get_by_role("heading", name="设备预览目录", exact=True)).to_be_visible()
        expect(page.locator("script[src], link[href], iframe, object, embed")).to_have_count(0)
        cards = page.locator(".asset-card")
        expect(cards).to_have_count(len(selected_ids))
        for asset_id, asset in assets.items():
            if asset_id not in selected_ids:
                expect(page.locator("body")).not_to_contain_text(asset_id)
                expect(page.locator("body")).not_to_contain_text(asset["name"])
                continue
            card = cards.filter(has=page.get_by_role("heading", name=asset["name"], exact=True))
            expect(card).to_have_count(1)
            expect(card).to_contain_text(asset_id)
            expect(card).to_contain_text(room_code)
            expect(card.locator("dt")).to_have_text(["资产编号", "房间", "类型", "状态", "标签", "序列号", "模型"])
            expect(card.locator("dd").nth(2)).to_have_text(asset["asset_type"] or "未知")
            expect(card.locator("dd").nth(4)).to_have_text("、".join(asset.get("tags") or []) or "无")
            expect(card.locator("dd").nth(5)).to_have_text(asset["serial_number"] or "—")
            if asset_id not in thumbnails:
                expect(card.locator("img")).to_have_count(0)
                expect(card.locator(".missing-preview")).to_have_text("暂无预览图")
                continue
            image = card.locator("img").evaluate("""async image => {
              await image.decode();
              return {src: image.currentSrc, width: image.naturalWidth, height: image.naturalHeight};
            }""")
            prefix = "data:image/png;base64,"
            if not image["src"].startswith(prefix) or min(image["width"], image["height"]) <= 0:
                raise AssertionError(f"{asset_id} 内嵌 PNG 未正确解码。")
            if base64.b64decode(image["src"][len(prefix):], validate=True) != thumbnails[asset_id]:
                raise AssertionError(f"{asset_id} 内嵌图片与真实缩略图字节不一致。")
        page.screenshot(path=str(output_dir / "catalog-offline.png"), full_page=True)
        search = page.get_by_label("按设备名称搜索")
        visible_cards = page.locator(".asset-card:visible")
        for query, expected_ids in (
            (f"  {assets[first_image_id]['name'][:2]}  ", (first_image_id,)),
            (assets[second_image_id]["name"], (second_image_id,)),
            ("不存在的设备名称", ()),
            (first_image_id, ()),
            ("", selected_ids),
        ):
            search.fill(query)
            expect(visible_cards).to_have_count(len(expected_ids))
            expect(page.locator("#result-count")).to_have_text(f"显示 {len(expected_ids)} 台设备")
            for asset_id in expected_ids:
                expect(visible_cards.filter(has_text=asset_id)).to_have_count(1)
            if len(expected_ids) == 1:
                page.screenshot(path=str(output_dir / "catalog-name-filter.png"), full_page=True)


def _verify_browser(work_dir, output_dir, static_dir, report, sensitive):
    from playwright.sync_api import expect, sync_playwright
    from smoke_scene_asset_gallery import _api_json, _attach_browser_monitors, _chromium_executable, running_app

    example = _load_example()
    selected_ids = tuple(asset["asset_id"] for asset in example["assets"])
    fixtures = _prepare_images(work_dir, example["assets"])
    report["example_assets"] = list(selected_ids)
    sources = {asset_id: path.read_bytes() for asset_id, path in fixtures.items()}
    report["source_sha256"] = {asset_id: hashlib.sha256(data).hexdigest() for asset_id, data in sources.items()}
    username, password, secret = "catalog-smoke-admin", secrets.token_urlsafe(32), secrets.token_hex(32)
    sensitive.extend((username, password, secret))
    environment = {
        **os.environ,
        "TMPDIR": str(work_dir.parent), "TMP": str(work_dir.parent), "TEMP": str(work_dir.parent),
        "PYTHONDONTWRITEBYTECODE": "1",
        "SPATIAL_HUB_DB_PATH": str(work_dir / "preview-catalog.sqlite3"),
        "SPATIAL_HUB_SESSION_SECRET": secret,
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({username: {"password": password, "role": "admin"}}),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
        "SPATIAL_HUB_STATIC_DIR": str(static_dir),
    }
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    failures, checks = report["browser_errors"], report["checks"]
    with running_app(port, environment, work_dir / "backend.log") as base_url, sync_playwright() as runtime:
        browser = runtime.chromium.launch(
            executable_path=_chromium_executable(runtime), downloads_path=str(work_dir),
            env=environment, args=["--no-sandbox"],
        )
        try:
            with browser.new_context(accept_downloads=True, service_workers="block", viewport={"width": 1440, "height": 1000}) as context:
                _attach_browser_monitors(context, failures)
                context.set_default_timeout(20_000)
                page = context.new_page()
                page.goto(f"{base_url}/auth/login?next=/", wait_until="domcontentloaded")
                page.get_by_label("账号").fill(username)
                page.get_by_label("密码").fill(password)
                page.get_by_role("button", name="登录", exact=True).click()
                expect(page).to_have_url(f"{base_url}/")
                page.get_by_test_id("room-assets-tab").click()
                inventory_page = page.locator(".room-assets-page")
                room_picker = inventory_page.get_by_label("选择房间")
                room_picker.select_option(label=f"{example['room']['code']} · {example['room']['name']}")
                room_id = room_picker.input_value()
                expect(inventory_page.locator(".asset-table tbody tr")).to_have_count(5)
                export_button = page.get_by_test_id("download-asset-html-catalog")
                expect(export_button).to_be_disabled()
                for asset_id, path in fixtures.items():
                    with page.expect_response(
                        lambda response: response.request.method == "GET"
                        and urlsplit(response.url).path == f"/api/rooms/{room_id}/inventory"
                    ) as refreshed:
                        with page.expect_response(
                            lambda response: response.request.method == "PUT"
                            and urlsplit(response.url).path == f"/api/assets/{asset_id}/original-file"
                        ) as uploaded:
                            page.get_by_label(f"上传或替换资产 {asset_id} 的原文件").set_input_files(str(path))
                    _api_json(uploaded.value, failures)
                    _api_json(refreshed.value, failures)
                    expect(page.get_by_label(f"上传或替换资产 {asset_id} 的原文件")).to_be_enabled()
                inventory = _api_json(page.request.get(f"{base_url}/api/rooms/{room_id}/inventory"), failures)
                assets = {asset["asset_id"]: asset for asset in inventory["assets"]}
                for fixture in example["assets"]:
                    asset = assets[fixture["asset_id"]]
                    if asset["name"] != fixture["name"]:
                        raise AssertionError(f"{fixture['asset_id']} 的演示名称与合成示例不一致。")
                    if fixture["preview"] is None and (asset.get("image_preview") or asset.get("model_preview")):
                        raise AssertionError("缺图样例意外包含预览。")
                thumbnails = {}
                for asset_id, path in fixtures.items():
                    preview = assets[asset_id]["image_preview"]
                    if preview["filename"] != path.name:
                        raise AssertionError(f"{asset_id} 上传后未刷新图片预览。")
                    response = page.request.get(f"{base_url}{preview['thumbnail_url']}")
                    if response.status >= 500:
                        failures["server_errors"].append(f"{response.status} GET {preview['thumbnail_url']}")
                    if response.status != 200 or not response.headers.get("content-type", "").startswith("image/png"):
                        raise AssertionError(f"{asset_id} 真实缩略图 API 未返回 PNG。")
                    thumbnails[asset_id] = response.body()
                    if not thumbnails[asset_id].startswith(b"\x89PNG\r\n\x1a\n"):
                        raise AssertionError(f"{asset_id} 真实缩略图不是 PNG 文件。")
                checks.append("真实登录、PNG/JPEG 原图片上传及清单刷新成功")
                for phase in ("before", "after"):
                    if phase == "after":
                        sheet = page.get_by_test_id("asset-contact-sheet")
                        select_visible_assets = page.get_by_test_id("asset-contact-sheet-select-visible-assets")
                        select_visible_assets.check()
                        expect(select_visible_assets).to_be_checked()
                        expect(sheet.locator(".contact-sheet-card")).to_have_count(len(assets))
                        for asset_id in assets:
                            expect(page.get_by_test_id(f"asset-contact-sheet-select-{asset_id}")).to_be_checked()
                        checks.append("通过全选当前结果一次选择五台设备，包含全部缺图条目")
                        for asset_id in assets:
                            if asset_id not in selected_ids:
                                page.get_by_test_id(f"asset-contact-sheet-select-{asset_id}").uncheck()
                        expect(sheet.locator(".contact-sheet-card")).to_have_count(len(selected_ids))
                        sheet.screenshot(path=str(output_dir / "catalog-selection.png"))
                        catalog = output_dir / "asset-preview-catalog.html"
                        catalog_bytes = _download(page, export_button, catalog, "设备预览目录.html")
                        report["catalog_sha256"] = hashlib.sha256(catalog_bytes).hexdigest()
                        _verify_offline(browser, catalog, output_dir, assets, thumbnails, selected_ids, example["room"]["code"], failures)
                        checks.extend(("真实 UI 导出仅包含所选三台设备", "离线内嵌 PNG 字节匹配、解码和缺图提示通过", "离线名称筛选、无匹配及清空恢复通过"))
                    for asset_id, path in fixtures.items():
                        row = inventory_page.locator(".asset-table tbody tr").filter(has_text=asset_id)
                        downloaded = _download(page, row.get_by_role("button", name="下载原文件", exact=True), work_dir / f"{phase}-{path.name}", path.name)
                        if downloaded != sources[asset_id] or path.read_bytes() != sources[asset_id]:
                            raise AssertionError(f"{asset_id} {phase} 原文件字节发生变化。")
                checks.append("HTML 导出前后通过原有下载按钮下载的 PNG/JPEG 字节和源文件 SHA-256 均不变")
                page.wait_for_load_state("networkidle")
        finally:
            browser.close()
    if any(failures.values()):
        raise AssertionError("检测到浏览器错误、服务端 5xx 或离线网络请求，详见 browser-errors.json。")
    checks.append("console/page error、服务端 5xx 及离线网络请求均为零")


def main():
    sensitive = [str(ROOT)]
    report = {"result": "FAIL", "checks": [], "browser_errors": {
        "console_errors": [], "page_errors": [], "server_errors": [], "offline_network_requests": [],
    }}
    try:
        if not os.environ.get("TMPDIR"):
            raise RuntimeError("请设置仓库外的 TMPDIR；临时文件及烟测产物仅写入该目录。")
        temp_root = Path(os.environ["TMPDIR"]).expanduser().resolve()
        if not temp_root.is_dir() or temp_root.is_relative_to(ROOT):
            raise RuntimeError("TMPDIR 必须是仓库之外的已有临时目录。")
        output_dir = Path(os.environ.get("SMOKE_OUTPUT_DIR") or temp_root / "asset-preview-catalog-smoke").resolve()
        if output_dir == temp_root or not output_dir.is_relative_to(temp_root):
            raise RuntimeError("SMOKE_OUTPUT_DIR 必须位于 TMPDIR 内。")
        output_dir.mkdir(parents=True, exist_ok=True)
        static_dir = Path(os.environ.get("SMOKE_STATIC_DIR") or ROOT / "frontend/dist").resolve()
        sensitive.extend((str(temp_root), str(static_dir)))
        if not (static_dir / "index.html").is_file():
            raise RuntimeError("缺少前端生产构建；请先完成 npm run build 或设置 SMOKE_STATIC_DIR。本脚本不安装依赖。")
        with tempfile.TemporaryDirectory(prefix="asset-preview-catalog-work-", dir=temp_root) as temporary:
            work_dir = Path(temporary)
            sensitive.insert(0, str(work_dir))
            try:
                _verify_browser(work_dir, output_dir, static_dir, report, sensitive)
            finally:
                if (work_dir / "backend.log").is_file():
                    log = (work_dir / "backend.log").read_text(encoding="utf-8", errors="replace")
                    (output_dir / "backend.log").write_text(_sanitize(log, sensitive), encoding="utf-8")
        report["result"] = "PASS"
    except Exception as error:
        report["error"] = str(error)
    report["temporary_files_removed"] = "work_dir" not in locals() or not work_dir.exists()
    report = _sanitize(report, sensitive)
    if "output_dir" in locals() and output_dir.is_dir():
        for name, value in (("browser-errors.json", report["browser_errors"]), ("report.json", report)):
            (output_dir / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
