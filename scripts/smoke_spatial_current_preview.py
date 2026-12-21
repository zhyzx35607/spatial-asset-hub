#!/usr/bin/env python3
"""使用现有 Chromium 验证真实 UI 上传、目录定位与非空模型预览。"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import sys
import tempfile
from contextlib import ExitStack, suppress
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-STK-101-001"
MODEL = ROOT / "frontend/public/sample-data/models/comparison-workstation.obj"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def sanitize(value, replacements: dict[str, str]):
    if isinstance(value, dict):
        return {key: sanitize(item, replacements) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize(item, replacements) for item in value]
    if isinstance(value, str):
        for original, replacement in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
            value = value.replace(original, replacement)
        value = re.sub(r"https?://[^\s\"'<>]+", lambda match: urlsplit(match[0]).path, value)
        return re.sub(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?![\w.])", "<address>", value)
    return value


def catalog_row(page, base_url: str):
    page.goto(base_url + "/")
    page.get_by_role("button", name="资产借还与到期", exact=True).click()
    page.get_by_label("搜索设备").fill(ASSET_ID)
    table = page.locator(
        ".checkout-center > .checkout-assets-heading ~ .table-wrap table.checkout-table"
    )
    row = table.locator("tbody tr").filter(has_text=ASSET_ID)
    row.locator("a.checkout-asset-link").wait_for(state="visible")
    page.wait_for_load_state("networkidle")
    return row


def inspect_image(image, expected_path: str) -> dict:
    image.scroll_into_view_if_needed()
    image.wait_for(state="visible")
    result = image.evaluate(
        """async (image) => {
          await image.decode();
          const response = await fetch(image.currentSrc, {cache: 'no-store'});
          const source = new URL(image.currentSrc);
          const resource = new URL(response.url);
          const bytes = new Uint8Array(await response.arrayBuffer());
          const width = image.naturalWidth;
          const height = image.naturalHeight;
          const canvas = document.createElement('canvas');
          canvas.width = width;
          canvas.height = height;
          const drawing = canvas.getContext('2d');
          drawing.drawImage(image, 0, 0);
          const pixels = drawing.getImageData(0, 0, width, height).data;
          const colors = new Set();
          let foreground = 0;
          let minimumX = width, minimumY = height, maximumX = -1, maximumY = -1;
          for (let offset = 0; offset < pixels.length; offset += 4) {
            const red = pixels[offset], green = pixels[offset + 1], blue = pixels[offset + 2];
            colors.add(`${red >> 4},${green >> 4},${blue >> 4}`);
            if (pixels[offset + 3] > 128 && Math.max(
              Math.abs(red - pixels[0]), Math.abs(green - pixels[1]), Math.abs(blue - pixels[2])
            ) > 40) {
              foreground += 1;
              const column = (offset / 4) % width;
              const row = Math.floor(offset / 4 / width);
              minimumX = Math.min(minimumX, column);
              maximumX = Math.max(maximumX, column);
              minimumY = Math.min(minimumY, row);
              maximumY = Math.max(maximumY, row);
            }
          }
          const bounds = image.getBoundingClientRect();
          return {
            path: source.pathname + source.search + source.hash,
            response_path: resource.pathname + resource.search,
            same_origin: source.origin === location.origin && resource.origin === location.origin,
            redirected: response.redirected,
            status: response.status,
            content_type: response.headers.get('content-type'),
            cache_control: response.headers.get('cache-control'),
            byte_length: bytes.length,
            png_signature: [137, 80, 78, 71, 13, 10, 26, 10].every((value, index) => bytes[index] === value),
            natural_width: width, natural_height: height,
            displayed_width: bounds.width, displayed_height: bounds.height,
            foreground_ratio: foreground / (width * height),
            foreground_width_ratio: (maximumX - minimumX + 1) / width,
            foreground_height_ratio: (maximumY - minimumY + 1) / height,
            color_buckets: colors.size
          };
        }"""
    )
    require(result["path"] == expected_path and result["response_path"] == expected_path
            and result["same_origin"] and not result["redirected"],
            f"预览指向错误的模型资源：{result}")
    require(
        result["status"] == 200
        and (result["content_type"] or "").startswith("image/png")
        and result["png_signature"]
        and result["byte_length"] > 100
        and result["natural_width"] >= 100
        and result["natural_height"] >= 100
        and result["displayed_width"] >= 30
        and result["displayed_height"] >= 25
        and 0.02 <= result["foreground_ratio"] <= 0.95
        and result["foreground_width_ratio"] >= 0.2
        and result["foreground_height_ratio"] >= 0.2
        and result["color_buckets"] >= 8,
        f"模型图像未成功渲染可见的非空几何：{result}",
    )
    return result


def attach_monitors(context, errors: dict, resources: list) -> None:
    def watch_page(page):
        page.on("console", lambda message: errors["console_errors"].append(message.text)
                if message.type == "error" else None)
        page.on("pageerror", lambda error: errors["page_errors"].append(str(error)))

    def watch_response(response):
        path = urlsplit(response.url).path
        if response.status >= 400:
            errors["http_errors"].append(f"{response.status} {response.request.method} {path}")
        if re.fullmatch(r"/api/asset-models/\d+/(?:thumbnail|preview|download)", path):
            resources.append({"path": path, "status": response.status,
                              "resource_type": response.request.resource_type,
                              "content_type": response.headers.get("content-type")})

    def watch_failed_request(request):
        if request.failure != "net::ERR_ABORTED":
            errors["failed_requests"].append(f"{request.failure} {urlsplit(request.url).path}")

    context.on("page", watch_page)
    context.on("response", watch_response)
    context.on("requestfailed", watch_failed_request)


def browser_check(base_url: str, username: str, password: str, evidence: Path, report: dict) -> None:
    from playwright.sync_api import expect, sync_playwright
    from smoke_scene_asset_gallery import _chromium_executable, _download_and_compare

    with tempfile.TemporaryDirectory(
        prefix="spatial-browser-", dir=tempfile.gettempdir()
    ) as scratch, sync_playwright() as runtime, ExitStack() as cleanup:
        browser_tmpdir = scratch
        if sys.platform == "linux":
            # Keep Unix socket paths short while all files remain inside TMPDIR.
            scratch_fd = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
            cleanup.callback(os.close, scratch_fd)
            browser_tmpdir = f"/proc/{os.getpid()}/fd/{scratch_fd}"
        browser = runtime.chromium.launch(
            executable_path=_chromium_executable(runtime), env={**os.environ, "TMPDIR": browser_tmpdir}
        )
        cleanup.callback(browser.close)
        context = browser.new_context(viewport={"width": 1440, "height": 1100})
        cleanup.callback(context.close)
        context.set_default_timeout(30_000)
        attach_monitors(context, report["browser_errors"], report["resource_responses"])
        page = context.new_page()

        def screenshot(target, filename: str):
            target.locator("input").evaluate_all(
                """(inputs, account) => {
                  for (const input of inputs) {
                    if (input.value === account) {
                      input.setAttribute('data-smoke-account-mask', '');
                    }
                  }
                }""",
                username,
            )
            account_fields = target.locator("input[data-smoke-account-mask]")
            try:
                target.screenshot(
                    path=str(evidence / filename),
                    full_page=True,
                    mask=[target.locator('input[type="password"]'), account_fields],
                )
            finally:
                account_fields.evaluate_all(
                    "fields => fields.forEach(field => field.removeAttribute('data-smoke-account-mask'))"
                )
            report["screenshots"].append(filename)

        try:
            page.goto(base_url + "/auth/login?next=%2F")
            page.get_by_label("账号").fill(username)
            page.get_by_label("密码").fill(password)
            page.get_by_role("button", name="登录", exact=True).click()
            expect(page).to_have_url(base_url + "/")
            identity = page.request.get(base_url + "/auth/me")
            require(identity.status == 200 and identity.json() == {"username": username, "role": "admin"},
                    "浏览器未建立管理员登录会话。")
            row = catalog_row(page, base_url)
            row.locator("a.checkout-asset-link").click()
            page.wait_for_url(base_url + f"/assets/{ASSET_ID}")
            form = page.locator("#asset-model-form")
            form.locator('input[type="file"]').set_input_files(str(MODEL))
            with page.expect_navigation(wait_until="load"):
                with page.expect_response(lambda response: response.request.method == "PUT"
                                          and urlsplit(response.url).path == f"/api/assets/{ASSET_ID}/model") as uploaded:
                    form.get_by_role("button", name=re.compile("^(导入模型|替换模型)$")).click()
            upload_status = uploaded.value.status
            require(upload_status == 200, f"真实 UI 上传失败：HTTP {upload_status}")
            asset_response = page.request.get(base_url + f"/api/assets/{ASSET_ID}")
            require(asset_response.status == 200,
                    f"上传后无法读取资产模型元数据：HTTP {asset_response.status}")
            asset = asset_response.json()
            require(asset.get("asset_id") == ASSET_ID and isinstance(asset.get("model_preview"), dict),
                    f"上传后的资产模型元数据无效：{asset}")
            model = asset["model_preview"]
            require(model["filename"] == MODEL.name and model["format"] == "OBJ"
                    and model["triangle_count"] > 0, f"上传后的几何元数据无效：{model}")
            for kind in ("thumbnail", "preview", "download"):
                require(bool(re.fullmatch(rf"/api/asset-models/\d+/{kind}", model[f"{kind}_url"])),
                        f"模型资源不是受控的同源地址：{kind}")
            report["upload"] = {"status": upload_status, **model}
            report["checks"].append("通过官方登录、资产列表和详情表单上传仓库 OBJ 样例")
            expect(page.locator("#asset-model-preview")).to_contain_text(MODEL.name)
            report["rendering"]["detail"] = inspect_image(
                page.locator("#asset-model-preview img"), model["preview_url"]
            )
            screenshot(page, "01-uploaded-detail.png")

            browser_download = _download_and_compare(
                page,
                page.locator("#asset-model-preview").get_by_role("link", name="下载原文件", exact=True),
                MODEL,
                Path(scratch) / "downloaded-original.obj",
            )
            original = context.request.get(base_url + model["download_url"])
            require(original.status == 200 and original.body() == MODEL.read_bytes(),
                    "原文件下载未返回刚上传的真实模型字节。")
            require(original.headers.get("cache-control") == "private, no-store"
                    and original.headers.get("x-content-type-options") == "nosniff",
                    "原文件下载的隐私或 MIME 防护发生变化。")
            report["download"] = {"status": original.status, "byte_length": len(original.body()),
                                  "matches_uploaded_sample": True, "browser": browser_download}

            row = catalog_row(page, base_url)
            card = row.locator(".asset-model-preview")
            expect(card).to_contain_text(MODEL.name)
            expect(card).to_contain_text("OBJ")
            report["rendering"]["catalog"] = inspect_image(card.locator("img"), model["thumbnail_url"])
            screenshot(page, "02-catalog-thumbnail.png")
            with page.expect_popup() as opened:
                card.locator("img").click()
            popup = opened.value
            popup.wait_for_url(base_url + f"/assets/{ASSET_ID}")
            expect(popup.locator("#asset-model-form")).to_be_visible()
            report["rendering"]["reopened_detail"] = inspect_image(
                popup.locator("#asset-model-preview img"), model["preview_url"]
            )
            screenshot(popup, "03-reopened-detail.png")
            report["checks"].append("目录缩略图与点击后打开的对应详情均返回真实 PNG 且含非空几何像素")

            anonymous = runtime.request.new_context(base_url=base_url)
            try:
                for kind, expected in (("thumbnail", 200), ("preview", 401), ("download", 401)):
                    response = anonymous.get(model[f"{kind}_url"], max_redirects=0)
                    report["anonymous_access"][kind] = response.status
                    require(response.status == expected, f"匿名 {kind} 访问限制改变：HTTP {response.status}")
            finally:
                anonymous.dispose()
            require(report["rendering"]["detail"]["cache_control"] == "private, no-store"
                    and report["rendering"]["catalog"]["cache_control"] == "max-age=3600",
                    "预览或公开缩略图的缓存限制发生变化。")
            report["checks"].append("下载字节与样例一致；缩略图公开，预览和原文件保持登录限制及缓存策略")
            page.wait_for_load_state("networkidle")
            popup.wait_for_load_state("networkidle")
            for kind in ("thumbnail", "preview"):
                require(any(resource["path"] == model[f"{kind}_url"]
                            and resource["resource_type"] == "image"
                            and resource["status"] == 200
                            and (resource["content_type"] or "").startswith("image/png")
                            for resource in report["resource_responses"]),
                        f"未捕获浏览器实际加载的 {kind} PNG 响应。")
            require(not any(report["browser_errors"].values()),
                    f"浏览器出现错误：{report['browser_errors']}")
        except Exception:
            for index, active_page in enumerate(context.pages, start=1):
                with suppress(Exception):
                    screenshot(active_page, f"99-failure-{index}.png")
            raise


def verify(static_dir: Path, evidence: Path) -> dict:
    sys.dont_write_bytecode = True
    report = {
        "verified_at": datetime.now(UTC).isoformat(), "status": "failed", "asset_id": ASSET_ID,
        "application": "real FastAPI and production Vue frontend; no mocked requests",
        "checks": [], "upload": {}, "rendering": {}, "resource_responses": [], "download": {},
        "anonymous_access": {}, "screenshots": [],
        "browser_errors": {"console_errors": [], "page_errors": [], "http_errors": [], "failed_requests": []},
    }
    username = "preview-smoke-admin"
    password, secret = secrets.token_urlsafe(32), secrets.token_hex(32)
    replacements = {password: "<password>", secret: "<session-secret>",
                    username: "<username>",
                    str(evidence): "<evidence>", str(ROOT): "<repository>",
                    str(static_dir): "<frontend>", str(Path.home()): "<home>",
                    str(Path(tempfile.gettempdir()).resolve()): "<temporary>"}
    with tempfile.TemporaryDirectory(prefix="spatial-preview-runtime-") as temporary:
        workdir = Path(temporary)
        replacements[str(workdir)] = "<runtime>"
        app_log = workdir / "app.log"
        try:
            from smoke_scene_asset_gallery import running_app

            require((static_dir / "index.html").is_file(),
                    "缺少生产前端；请先运行 npm --prefix frontend run build，或指定 --static-dir。")
            require(MODEL.is_file(), "缺少仓库中的 comparison-workstation.obj 样例。")
            environment = {
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
                "SPATIAL_HUB_DB_PATH": str(workdir / "smoke.sqlite3"),
                "SPATIAL_HUB_MODEL_FILES_ROOT": str(workdir / "model-files"),
                "SPATIAL_HUB_STATIC_DIR": str(static_dir),
                "SPATIAL_HUB_SESSION_SECRET": secret,
                "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({username: {"password": password, "role": "admin"}}),
                "SPATIAL_HUB_COOKIE_SECURE": "false",
            }
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            with running_app(port, environment, app_log) as base_url:
                browser_check(base_url, username, password, evidence, report)
            report["status"] = "passed"
        except Exception as error:
            report["error"] = str(error)
        finally:
            report = sanitize(report, replacements)
            for filename, value in (("report.json", report), ("browser-errors.json", report["browser_errors"])):
                (evidence / filename).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (evidence / "app.log").write_text(
                sanitize(app_log.read_text(encoding="utf-8", errors="replace") if app_log.exists() else "", replacements),
                encoding="utf-8",
            )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", nargs="?", default=os.environ.get("SMOKE_OUTPUT_DIR"),
                        help="保留证据的临时目录，默认在 TMPDIR 下创建新目录")
    parser.add_argument("--static-dir", type=Path,
                        default=Path(os.environ.get("SMOKE_STATIC_DIR") or ROOT / "frontend/dist"),
                        help="已构建的 API 模式前端目录；不自动安装依赖或下载浏览器")
    arguments = parser.parse_args()
    evidence = (Path(arguments.output_dir).expanduser().resolve() if arguments.output_dir
                else Path(tempfile.mkdtemp(prefix="spatial-current-preview-")))
    require(evidence.is_relative_to(Path(tempfile.gettempdir()).resolve()) and not evidence.is_relative_to(ROOT),
            "证据目录必须位于 TMPDIR 下且不在源码仓库内。")
    evidence.mkdir(parents=True, exist_ok=True)
    report = verify(arguments.static_dir.expanduser().resolve(), evidence)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    evidence_label = "$TMPDIR/" + str(evidence.relative_to(temporary_root))
    print(json.dumps({**report, "evidence_dir": evidence_label}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
