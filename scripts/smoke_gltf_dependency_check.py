#!/usr/bin/env python3
"""使用现有 Chromium 验证 glTF 关联文件检查、修复与只读性。"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from struct import pack
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-A105-001"
BUFFER_PATH = "geometry/triangle.bin"
IMAGE_PATH = "textures/albedo.png"
IMAGE_URI = "./textures/albedo%2Epng"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def chromium_executable(playwright) -> str:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
    if configured:
        executable = Path(configured).expanduser()
        require(executable.is_file() and os.access(executable, os.X_OK), f"Chromium 不可执行：{executable}")
        return str(executable)
    cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / ".cache/ms-playwright").expanduser()
    candidates = sorted(
        cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
        reverse=True,
    )
    candidates.append(Path(playwright.chromium.executable_path))
    for pattern in (
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
    ):
        candidates.extend(sorted(cache.glob(pattern), reverse=True))
    for executable in candidates:
        if executable.is_file() and os.access(executable, os.X_OK):
            return str(executable)
    raise RuntimeError(
        "未找到现有 Chromium；请设置 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH "
        "或 PLAYWRIGHT_BROWSERS_PATH。本脚本不会下载浏览器。"
    )


@contextmanager
def running_app(env: dict[str, str], log_path: Path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"FastAPI 启动失败：\n{log_path.read_text(encoding='utf-8')[-4000:]}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            yield base_url
                            return
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            raise RuntimeError(f"等待 FastAPI 启动超时，请查看 {log_path}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def png_bytes() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        payload = kind + data
        return pack(">I", len(data)) + payload + pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x35\x82\xc8"))
        + chunk(b"IEND", b"")
    )


def create_fixture(source: Path) -> dict[str, bytes]:
    buffer = pack("<9f6f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2) + b"\x00\x00"
    document = {
        "asset": {"version": "2.0", "generator": "spatial-asset-hub dependency smoke"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
        "buffers": [{"uri": BUFFER_PATH, "byteLength": len(buffer)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24, "target": 34962},
            {"buffer": 0, "byteOffset": 60, "byteLength": 6, "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "images": [{"uri": IMAGE_URI}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": True}],
    }
    write_json(source, document)
    return {BUFFER_PATH: buffer, IMAGE_PATH: png_bytes()}


def directory_hashes(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): sha256(path.read_bytes())
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def attach_monitors(context, failures: dict[str, list[str]], base_url: str) -> None:
    def watch_page(page) -> None:
        page.on("console", lambda message: failures["console_errors"].append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))
        page.on(
            "response",
            lambda response: failures["server_errors"].append(
                f"{response.status} {response.request.method} {urlsplit(response.url).path}"
            ) if response.status >= 500 else None,
        )

    def local_only(route) -> None:
        if urlsplit(route.request.url).netloc != urlsplit(base_url).netloc:
            failures["external_requests"].append(route.request.url)
            route.abort()
        else:
            route.continue_()

    context.on("page", watch_page)
    context.route("**/*", local_only)


def upload_model(page, source: Path) -> dict[str, object]:
    form = page.locator("#asset-model-form")
    form.locator('input[type="file"]').set_input_files(str(source))
    page.evaluate(
        """expectedPath => {
          const key = "__gltfDependencySmokeUpload";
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
        f"/api/assets/{ASSET_ID}/model",
    )
    with page.expect_navigation(wait_until="load"):
        form.locator('button[type="submit"]').click()
    result = page.evaluate(
        """() => {
          const key = "__gltfDependencySmokeUpload";
          const value = localStorage.getItem(key);
          localStorage.removeItem(key);
          return value ? JSON.parse(value) : null;
        }"""
    )
    require(isinstance(result, dict), "模型上传成功响应未被烟测捕获。")
    return result


def downloaded_hash(context, path: str) -> str:
    response = context.request.get(path)
    require(response.status == 200, f"模型原文件下载失败，HTTP {response.status}。")
    return sha256(response.body())


def check_state(page, context, model_id: int, source: Path, files: Path, expected_hashes: dict[str, str],
                original_hash: str, missing: bool, name: str, output: Path,
                legacy: bool = False) -> dict[str, object]:
    from playwright.sync_api import expect

    before = directory_hashes(files)
    require(before == expected_hashes, f"检查前的依赖文件不符：{before}")
    endpoint = f"/api/asset-models/{model_id}/dependencies"
    with page.expect_response(lambda response: urlsplit(response.url).path == endpoint) as response_info:
        page.locator("#model-dependencies-check").click()
    response = response_info.value
    require(response.status == 200, f"关联文件检查失败，HTTP {response.status}：{response.text()}")
    require(response.headers.get("cache-control") == "private, no-store", "检查结果不应缓存。")
    payload = response.json()
    write_json(output / f"{name}-api.json", payload)
    expected_dependencies = [
        {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
        {"kind": "image", "index": 0, "path": IMAGE_PATH, "status": "missing" if missing else "present"},
    ]
    require(payload.get("model_id") == model_id and payload.get("filename") == source.name, f"检查模型身份不符：{payload}")
    require(payload.get("dependencies") == expected_dependencies, f"关联文件状态不符：{payload}")
    require(payload.get("missing_files") == ([IMAGE_PATH] if missing else []), f"缺件路径不符：{payload}")
    require(isinstance(payload.get("missing_text"), str) and "缺" in payload["missing_text"], "缺少中文缺件清单。")
    if missing:
        require(payload["missing_text"].count(IMAGE_PATH) == 1, "中文缺件清单应且仅应包含缺失贴图一次。")
    expected_repair_items = [{
        "model": source.name,
        "uri": IMAGE_URI,
        "expected_path": f"{model_id}/{IMAGE_PATH}",
    }] if missing and not legacy else []
    if legacy:
        require("repair_items" not in payload and "repair_text" not in payload, "旧接口兼容场景不应包含新增字段。")
        copy_text = payload["missing_text"]
    else:
        require(payload.get("repair_items") == expected_repair_items, f"缺件修复项目不符：{payload}")
        require(isinstance(payload.get("repair_text"), str) and bool(payload["repair_text"].strip()), "缺少中文缺件修复清单。")
        copy_text = payload["repair_text"]
        if missing:
            for value in (source.name, IMAGE_URI, f"{model_id}/{IMAGE_PATH}"):
                require(value in copy_text, f"中文缺件修复清单未包含 {value}。")
    require(str(files.parent) not in json.dumps(payload, ensure_ascii=False), "接口泄露了服务端模型关联文件绝对路径。")

    expect(page.locator("#model-dependencies-results")).to_be_visible()
    expect(page.locator("#model-dependencies-status")).to_have_text(
        f"检查完成：共 2 项关联文件，缺失 {int(missing)} 项，未检查 0 项。"
    )
    rows = page.locator("#model-dependencies-rows tr")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).locator("td")).to_have_text([BUFFER_PATH, "缓冲", "存在"])
    expect(rows.nth(1).locator("td")).to_have_text([IMAGE_PATH, "贴图", "缺失" if missing else "存在"])
    expect(page.locator("#model-dependencies-missing-summary")).to_have_text(
        "缺失以下外部文件：" if missing else "未发现缺失的外部文件。"
    )
    expect(page.locator("#model-dependencies-missing-list li")).to_have_text([IMAGE_PATH] if missing else [])
    repair_results = page.locator("#model-dependencies-repair-results")
    repair_rows = page.locator("#model-dependencies-repair-rows tr")
    expect(repair_rows).to_have_count(len(expected_repair_items))
    if expected_repair_items:
        expect(repair_results).to_be_visible()
        expect(page.locator("#model-dependencies-repair-table th")).to_have_text(["模型", "原始引用", "预期本地位置"])
        expect(repair_rows.nth(0).locator("td")).to_have_text([source.name, IMAGE_URI, f"{model_id}/{IMAGE_PATH}"])
        expect(page.locator("#model-dependencies-repair-note")).to_contain_text("相对于模型关联文件根目录")
    else:
        expect(repair_results).to_be_hidden()
    page.locator("#model-dependencies-copy").click()
    expect(page.locator("#model-dependencies-copy-status")).to_have_text("中文缺件清单已复制。")
    clipboard = page.evaluate("async () => await navigator.clipboard.readText()")
    require(clipboard == copy_text, "剪贴板内容与接口优先提供的中文缺件修复清单不一致。")
    expect(page.locator("#model-dependencies-copy-text")).to_be_hidden()
    expect(page.locator('label[for="model-dependencies-copy-text"]')).to_be_hidden()
    screenshot = output / f"{name}.png"
    page.locator("#asset-model-preview").screenshot(path=str(screenshot))
    after = directory_hashes(files)
    source_hash = sha256(source.read_bytes())
    download_hash = downloaded_hash(context, f"/api/asset-models/{model_id}/download")
    require(after == before, "关联文件检查或复制修改了依赖文件。")
    require(source_hash == download_hash == original_hash, "关联文件检查或复制修改了模型原文件。")
    return {
        "api_response": payload,
        "api_evidence": f"{name}-api.json",
        "screenshot": screenshot.name,
        "clipboard_text": clipboard,
        "dependency_hashes_before": before,
        "dependency_hashes_after": after,
        "source_sha256": source_hash,
        "download_sha256": download_hash,
    }


def verify(output: Path, temp_parent: Path) -> dict[str, object]:
    failures: dict[str, list[str]] = {"console_errors": [], "page_errors": [], "server_errors": [], "external_requests": []}
    report: dict[str, object] = {
        "started_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "asset_id": ASSET_ID,
        "output_directory": output.name,
        "browser_errors": failures,
        "states": {},
    }
    try:
        from playwright.sync_api import expect, sync_playwright

        static_dir = Path(os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")).expanduser().resolve()
        require((static_dir / "index.html").is_file(), f"缺少既有前端构建：{static_dir}；可通过 SMOKE_STATIC_DIR 指定。")
        username = "gltf-dependency-smoke-admin"
        password = secrets.token_urlsafe(32)
        with tempfile.TemporaryDirectory(prefix="gltf-dependency-work-", dir=temp_parent) as temporary:
            work = Path(temporary)
            source = work / "dependency-triangle.gltf"
            fixture = create_fixture(source)
            original_hash = sha256(source.read_bytes())
            all_hashes = {path: sha256(content) for path, content in fixture.items()}
            files_root = work / "model-files"
            env = {
                **os.environ,
                "SPATIAL_HUB_DB_PATH": str(work / "smoke.sqlite3"),
                "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
                "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({username: {"password": password, "role": "admin"}}),
                "SPATIAL_HUB_COOKIE_SECURE": "false",
                "SPATIAL_HUB_STATIC_DIR": str(static_dir),
                "SPATIAL_HUB_MODEL_FILES_ROOT": str(files_root),
            }
            with running_app(env, output / "app.log") as base_url, sync_playwright() as playwright:
                executable = chromium_executable(playwright)
                report["chromium_executable"] = Path(executable).name
                browser = playwright.chromium.launch(executable_path=executable)
                try:
                    context = browser.new_context(
                        base_url=base_url, viewport={"width": 1440, "height": 1100},
                        permissions=["clipboard-read", "clipboard-write"],
                    )
                    attach_monitors(context, failures, base_url)
                    page = context.new_page()
                    page.set_default_timeout(15_000)
                    try:
                        page.goto(f"{base_url}/auth/login?{urlencode({'next': '/'})}")
                        page.get_by_label("账号").fill(username)
                        page.get_by_label("密码").fill(password)
                        page.get_by_role("button", name="登录", exact=True).click()
                        expect(page).to_have_url(base_url + "/")
                        page.goto(f"{base_url}/assets/{ASSET_ID}")
                        page.locator("#asset-model-form").wait_for(state="visible")
                        metadata = upload_model(page, source)
                        report["upload"] = metadata
                        model_id = int(str(metadata["download_url"]).split("/")[-2])
                        files = files_root / str(model_id)
                        for relative, content in fixture.items():
                            target = files / relative
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(content)
                        require(downloaded_hash(context, str(metadata["download_url"])) == original_hash, "上传的 glTF 原文件已发生变化。")
                        states = report["states"]
                        states["complete"] = check_state(page, context, model_id, source, files, all_hashes, original_hash, False, "01-complete", output)
                        texture = files / IMAGE_PATH
                        moved_texture = work / "moved-albedo.png"
                        texture.rename(moved_texture)
                        missing_hashes = {path: digest for path, digest in all_hashes.items() if path != IMAGE_PATH}
                        states["missing"] = check_state(page, context, model_id, source, files, missing_hashes, original_hash, True, "02-missing", output)
                        endpoint = f"**/api/asset-models/{model_id}/dependencies"

                        def legacy_response(route) -> None:
                            response = route.fetch()
                            payload = response.json()
                            payload.pop("repair_items", None)
                            payload.pop("repair_text", None)
                            route.fulfill(response=response, json=payload)

                        page.route(endpoint, legacy_response)
                        try:
                            states["legacy_missing"] = check_state(
                                page, context, model_id, source, files, missing_hashes, original_hash,
                                True, "02-legacy-missing", output, legacy=True,
                            )
                        finally:
                            page.unroute(endpoint, legacy_response)
                        moved_texture.rename(texture)
                        states["restored"] = check_state(page, context, model_id, source, files, all_hashes, original_hash, False, "03-restored", output)
                        require(states["complete"]["api_response"] == states["restored"]["api_response"], "补回贴图后未恢复原始检查结果。")
                        require(not any(failures.values()), f"浏览器或网络错误：{failures}")
                        report["original_sha256"] = original_hash
                        report["final_dependency_hashes"] = directory_hashes(files)
                        report["checks"] = [
                            "真实浏览器上传含外部 buffer 和 PNG 贴图的有效 glTF 2.0 模型",
                            "配套文件齐全、移走贴图、补回贴图三态接口与中文 UI 完全一致",
                            "三态缺件修复清单展示模型、原始引用与相对于关联文件根目录的预期位置",
                            "三态复制按钮均将接口 repair_text 原样写入真实系统剪贴板",
                            "旧接口缺少 repair_items、repair_text 时仍展示缺件路径并原样复制 missing_text",
                            "检查前后依赖目录、上传源与原文件下载 SHA-256 保持不变",
                            "console.error、pageerror、HTTP 5xx 和外部联网请求均为零",
                        ]
                    except Exception:
                        with suppress(Exception):
                            page.screenshot(path=str(output / "failure.png"), full_page=True, timeout=5000)
                        raise
                    finally:
                        context.close()
                finally:
                    browser.close()
        report["status"] = "passed"
        return report
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        write_json(output / "browser-errors.json", failures)
        write_json(output / "report.json", report)


def main() -> None:
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    output = Path(os.environ.get("SMOKE_OUTPUT_DIR") or temp_parent / "gltf-dependency-check-smoke").expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    try:
        report = verify(output, temp_parent)
    except Exception as error:
        print(json.dumps({"status": "failed", "error": str(error), "report": str(output / "report.json")}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from error
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
