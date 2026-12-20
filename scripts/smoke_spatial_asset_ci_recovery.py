#!/usr/bin/env python3
"""验证 glTF 贴图缺失后恢复时，CLI、依赖 API 与预览资源正确回归。"""

from __future__ import annotations

import json
import os
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "spatial_asset_hub" / "asset_models" / "gltf_dependencies.py"
BUFFER_PATH = "geometry/triangle.bin"
IMAGE_PATH = "textures/albedo.png"
ASSET_ID = "EQ-STK-101-003"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def png_bytes() -> bytes:
    def chunk(kind: bytes, content: bytes) -> bytes:
        payload = kind + content
        return (
            struct.pack(">I", len(content))
            + payload
            + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x35\x82\xc8"))
        + chunk(b"IEND", b"")
    )


def triangle_document(byte_length: int) -> dict:
    return {
        "asset": {"version": "2.0", "generator": "spatial asset CI recovery smoke"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [
            {
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                        "indices": 2,
                        "material": 0,
                    }
                ]
            }
        ],
        "buffers": [{"uri": BUFFER_PATH, "byteLength": byte_length}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 24, "target": 34962},
            {"buffer": 0, "byteOffset": 60, "byteLength": 6, "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0, 0, 0],
                "max": [1, 1, 0],
            },
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "images": [{"uri": IMAGE_PATH}],
        "textures": [{"source": 0}],
        "materials": [
            {
                "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                "doubleSided": True,
            }
        ],
    }


def require_model_links(model: Path, model_bytes: bytes, buffer: Path, buffer_bytes: bytes) -> None:
    require(model.read_bytes() == model_bytes, "检查流程改写了 glTF 模型文件。")
    require(buffer.read_bytes() == buffer_bytes, "检查流程改写或移走了几何 buffer。")
    document = json.loads(model_bytes)
    primitive = document["meshes"][0]["primitives"][0]
    require(primitive.get("material") == 0, "三角形未关联预期材质。")
    require(
        document["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] == 0,
        "材质未关联预期贴图。",
    )
    require(
        document["textures"][0]["source"] == 0
        and document["images"][0]["uri"] == IMAGE_PATH,
        "材质贴图未关联待恢复的图片文件。",
    )


def inspect(model: Path, working_directory: Path, temporary_root: Path, expected_exit: int) -> dict:
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary_root)
    command = [sys.executable, "-I", "-B", str(ENTRYPOINT), str(model), "--json"]
    result = subprocess.run(
        command,
        cwd=working_directory,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    require(
        result.returncode == expected_exit,
        f"检查器退出码应为 {expected_exit}，实际为 {result.returncode}；"
        f"诊断：{(result.stderr or result.stdout).strip() or '无输出'}",
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"检查器未输出有效 JSON：{result.stdout[:400]!r}") from exc
    require(isinstance(payload, dict), "检查器 JSON 顶层不是对象。")
    return payload


def require_state(payload: dict, status: str, missing: bool) -> None:
    expected_dependencies = [
        {"kind": "buffer", "index": 0, "path": BUFFER_PATH, "status": "present"},
        {"kind": "image", "index": 0, "path": IMAGE_PATH, "status": status},
    ]
    require(
        payload.get("dependencies") == expected_dependencies,
        f"贴图状态应为“{status}”，实际依赖为 {payload.get('dependencies')!r}。",
    )
    expected_missing = [IMAGE_PATH] if missing else []
    require(
        payload.get("missing_files") == expected_missing,
        f"缺失文件列表应为 {expected_missing!r}，实际为 {payload.get('missing_files')!r}。",
    )
    missing_text = payload.get("missing_text")
    require(isinstance(missing_text, str), "检查器缺少中文缺失提示。")
    if missing:
        require(
            IMAGE_PATH in missing_text,
            f"中文缺失提示未列出 {IMAGE_PATH}：{missing_text!r}",
        )
    else:
        require("未发现缺失文件" in missing_text, f"完整状态提示不明确：{missing_text!r}")


def require_preview_entry(client, model_id: int) -> None:
    class Links(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.urls: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == "a":
                self.urls.extend(value for name, value in attrs if name == "href" and value)

    response = client.get(f"/assets/{ASSET_ID}")
    require(response.status_code == 200, f"无法打开资产详情：HTTP {response.status_code}。")
    links = Links()
    links.feed(response.text)
    require(
        any(
            urlsplit(url).path == "/gltf-preview.html"
            and parse_qs(urlsplit(url).query).get("model") == [str(model_id)]
            for url in links.urls
        ),
        f"资产详情未提供当前模型 {model_id} 的 glTF 预览入口。",
    )


def inspect_api(
    client,
    model_id: int,
    model_bytes: bytes,
    buffer_bytes: bytes,
    image_bytes: bytes,
    missing: bool,
) -> dict:
    base = f"/api/asset-models/{model_id}"
    response = client.get(f"{base}/dependencies")
    require(
        response.status_code == 200,
        f"依赖 API 应返回 HTTP 200，实际为 {response.status_code}：{response.text[:400]}",
    )
    require(response.headers.get("cache-control") == "private, no-store", "依赖 API 缓存策略不符。")
    payload = response.json()
    require(payload.get("model_id") == model_id, "依赖 API 返回了错误的模型编号。")
    require(payload.get("filename") == "scene.gltf", "依赖 API 返回了错误的模型文件名。")
    require_state(payload, "missing" if missing else "present", missing=missing)

    original = client.get(f"{base}/download")
    require(
        original.status_code == 200 and original.content == model_bytes,
        "API 检查或预览流程改写了上传模型的原始字节。",
    )
    model = client.get(f"{base}/gltf/scene.gltf")
    if missing:
        require(
            model.status_code == 409,
            f"缺贴图时预览模型应返回 HTTP 409，实际为 {model.status_code}。",
        )
        detail = model.json().get("detail")
        require(
            isinstance(detail, dict) and detail.get("missing_files") == [IMAGE_PATH],
            f"预览拒绝响应未准确列出缺失贴图：{detail!r}",
        )
    else:
        require(
            model.status_code == 200 and model.content == model_bytes,
            f"完整状态未返回原始 glTF：HTTP {model.status_code}。",
        )
        require(
            model.headers.get("content-type", "").split(";")[0] == "model/gltf+json",
            "预览模型未使用 glTF JSON 内容类型。",
        )
    buffer = client.get(f"{base}/gltf/{BUFFER_PATH}")
    require(
        buffer.status_code == 200 and buffer.content == buffer_bytes,
        f"几何 buffer 在恢复流程中不可用或内容改变：HTTP {buffer.status_code}。",
    )
    image = client.get(f"{base}/gltf/{IMAGE_PATH}")
    if missing:
        require(
            image.status_code == 404,
            f"移走贴图后资源应返回 HTTP 404，实际为 {image.status_code}。",
        )
    else:
        require(
            image.status_code == 200 and image.content == image_bytes,
            f"贴图资源不可用或内容改变：HTTP {image.status_code}。",
        )
        require(image.headers.get("content-type") == "image/png", "贴图内容类型不符。")
    require_preview_entry(client, model_id)
    return payload


def run_api_smoke(
    temporary_root: Path, model_bytes: bytes, buffer_bytes: bytes, image_bytes: bytes
) -> None:
    db_path = temporary_root / "api.db"
    files_root = temporary_root / "api-model-files"
    environment = {
        "TMPDIR": str(temporary_root),
        "SPATIAL_HUB_DB_PATH": str(db_path),
        "SPATIAL_HUB_MODEL_FILES_ROOT": str(files_root),
        "SPATIAL_HUB_SESSION_SECRET": "ci-recovery-only-secret-with-at-least-32-bytes",
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
            {"ci-recovery.test": {"password": "synthetic-ci-recovery-pass", "role": "admin"}}
        ),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
    }
    with patch.dict(os.environ, environment):
        sys.path.insert(0, str(ROOT))
        from backend.app.main import create_app
        from fastapi.testclient import TestClient

        with TestClient(create_app(db_path=db_path, seed=True)) as client:
            login = client.post(
                "/auth/login",
                data={
                    "username": "ci-recovery.test",
                    "password": "synthetic-ci-recovery-pass",
                    "next": "/",
                },
                follow_redirects=False,
            )
            require(login.status_code == 303, f"合成用户登录失败：HTTP {login.status_code}。")
            upload = client.put(
                f"/api/assets/{ASSET_ID}/model",
                files={"file": ("scene.gltf", model_bytes, "model/gltf+json")},
            )
            require(upload.status_code == 200, f"上传 glTF 失败：HTTP {upload.status_code}。")
            model_id = upload.json().get("model_id")
            require(type(model_id) is int and model_id > 0, "上传响应缺少有效模型编号。")
            model_directory = files_root / str(model_id)
            buffer = model_directory / BUFFER_PATH
            image = model_directory / IMAGE_PATH
            buffer.parent.mkdir(parents=True)
            image.parent.mkdir(parents=True)
            buffer.write_bytes(buffer_bytes)
            image.write_bytes(image_bytes)

            complete = inspect_api(client, model_id, model_bytes, buffer_bytes, image_bytes, False)
            print("API 资源齐全：详情提供 glTF 入口，模型、buffer 和贴图均返回 HTTP 200。", flush=True)

            parked_image = temporary_root / "api-parked-albedo.png"
            image.rename(parked_image)
            inspect_api(client, model_id, model_bytes, buffer_bytes, image_bytes, True)
            require(not image.exists(), "API 检查意外重新创建了缺失贴图。")
            print("API 移走贴图：依赖为 missing，模型预览 HTTP 409，贴图 HTTP 404，buffer 仍可读取。", flush=True)

            parked_image.rename(image)
            restored = inspect_api(client, model_id, model_bytes, buffer_bytes, image_bytes, False)
            require(restored == complete, "API 恢复后的依赖结果未与初始完整状态一致。")
            require(buffer.read_bytes() == buffer_bytes, "API 流程改写或移走了几何 buffer。")
            require(image.read_bytes() == image_bytes, "API 流程改写了恢复后的贴图。")
            print("API 修复后：同一模型及依赖全部恢复 HTTP 200，原文件和依赖字节保持不变。", flush=True)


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
def running_app(environment: dict[str, str], log_path: Path):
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
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    log.flush()
                    raise RuntimeError(f"FastAPI 启动失败：\n{log_path.read_text(encoding='utf-8')[-4000:]}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            yield base_url
                            return
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            log.flush()
            raise RuntimeError(f"等待 FastAPI 启动超时：\n{log_path.read_text(encoding='utf-8')[-4000:]}")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def inspect_preview_state(page, missing: bool) -> dict[str, object]:
    from playwright.sync_api import expect

    status = page.locator("#gltf-preview-status")
    canvas = page.locator("#gltf-preview-canvas")
    counts = page.locator("#gltf-preview-counts")
    dependencies = page.locator("#gltf-preview-dependencies")
    if missing:
        expect(status).to_have_attribute("data-state", "blocked")
        expect(dependencies).to_be_visible()
        expect(dependencies.locator("li")).to_have_text([f"缺失：{IMAGE_PATH}"])
        expect(canvas).to_be_hidden()
        expect(counts).to_be_hidden()
        return {"state": "blocked", "missing_paths": [IMAGE_PATH], "canvas_visible": False, "counts_visible": False}

    expect(status).to_have_attribute("data-state", "ready")
    expect(canvas).to_be_visible()
    expect(counts).to_be_visible()
    values = {
        "meshes": page.locator("#gltf-mesh-count").inner_text(),
        "materials": page.locator("#gltf-material-count").inner_text(),
        "textures": page.locator("#gltf-texture-count").inner_text(),
    }
    require(values == {"meshes": "1", "materials": "1", "textures": "1"}, f"预览场景统计应为 1/1/1，实际为 {values!r}。")
    return {"state": "ready", "counts": {key: int(value) for key, value in values.items()}, "canvas_visible": True, "counts_visible": True}


def run_browser_smoke(
    temporary_root: Path, model_bytes: bytes, buffer_bytes: bytes, image_bytes: bytes
) -> None:
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError as exc:
        raise RuntimeError("真实浏览器 smoke 需要已安装的 Playwright Python 包；请先完成仓库依赖安装。") from exc

    static_dir = Path(os.environ.get("SPATIAL_HUB_STATIC_DIR", ROOT / "frontend/dist")).expanduser().resolve()
    require(
        (static_dir / "index.html").is_file() and (static_dir / "gltf-preview.html").is_file(),
        f"缺少 frontend/dist 构建产物：{static_dir}；请先运行 npm ci && npm run build，或设置 SPATIAL_HUB_STATIC_DIR。",
    )
    username = "ci-recovery-browser"
    password = secrets.token_urlsafe(24)
    files_root = temporary_root / "browser-model-files"
    environment = {
        **os.environ,
        "TMPDIR": str(temporary_root),
        "SPATIAL_HUB_DB_PATH": str(temporary_root / "browser.db"),
        "SPATIAL_HUB_MODEL_FILES_ROOT": str(files_root),
        "SPATIAL_HUB_STATIC_DIR": str(static_dir),
        "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
            {username: {"password": password, "role": "admin"}}
        ),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
    }
    failures: dict[str, list[str]] = {"console_errors": [], "page_errors": [], "server_errors": [], "external_requests": []}

    with running_app(environment, temporary_root / "browser-app.log") as base_url, sync_playwright() as playwright:
        executable = chromium_executable(playwright)
        browser = playwright.chromium.launch(executable_path=executable, args=["--enable-unsafe-swiftshader"])
        try:
            context = browser.new_context(base_url=base_url, viewport={"width": 1280, "height": 900})

            def monitor(page) -> None:
                page.on("console", lambda message: failures["console_errors"].append(message.text) if message.type == "error" else None)
                page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))
                page.on(
                    "response",
                    lambda response: failures["server_errors"].append(
                        f"{response.status} {response.request.method} {urlsplit(response.url).path}"
                    ) if response.status >= 500 else None,
                )

            context.on("page", monitor)

            def restrict_requests(route) -> None:
                if urlsplit(route.request.url).netloc != urlsplit(base_url).netloc:
                    failures["external_requests"].append(route.request.url)
                    route.abort()
                else:
                    route.continue_()

            context.route("**/*", restrict_requests)
            page = context.new_page()
            page.set_default_timeout(15_000)
            page.goto(f"{base_url}/auth/login?next=%2F")
            page.get_by_label("账号").fill(username)
            page.get_by_label("密码").fill(password)
            page.get_by_role("button", name="登录", exact=True).click()
            expect(page).to_have_url(base_url + "/")

            page.goto(f"{base_url}/assets/{ASSET_ID}")
            form = page.locator("#asset-model-form")
            form.locator('input[type="file"]').set_input_files(
                {"name": "scene.gltf", "mimeType": "model/gltf+json", "buffer": model_bytes}
            )
            upload_endpoint = f"/api/assets/{ASSET_ID}/model"
            page.evaluate(
                """expectedPath => {
                  const key = "__spatialAssetRecoveryUpload";
                  localStorage.removeItem(key);
                  const originalFetch = window.fetch.bind(window);
                  window.fetch = async (...args) => {
                    const response = await originalFetch(...args);
                    const request = args[0];
                    const requestUrl = typeof request === "string" ? request : request.url;
                    const method = (args[1]?.method ?? request.method ?? "GET").toUpperCase();
                    const path = new URL(requestUrl, window.location.href).pathname;
                    if (method === "PUT" && path === expectedPath) {
                      const body = await response.clone().json().catch(() => null);
                      localStorage.setItem(key, JSON.stringify({status: response.status, body}));
                    }
                    return response;
                  };
                }""",
                upload_endpoint,
            )
            with page.expect_response(
                lambda response: response.request.method == "PUT"
                and urlsplit(response.url).path == upload_endpoint
            ) as upload_response_info:
                with page.expect_navigation(wait_until="load"):
                    form.locator('button[type="submit"]').click()
            upload_response = upload_response_info.value
            upload_capture = page.evaluate(
                """() => {
                  const key = "__spatialAssetRecoveryUpload";
                  const value = localStorage.getItem(key);
                  localStorage.removeItem(key);
                  return value ? JSON.parse(value) : null;
                }"""
            )
            require(
                isinstance(upload_capture, dict),
                "模型上传成功响应未在页面导航前捕获。",
            )
            require(
                upload_response.status == upload_capture.get("status") == 200,
                f"浏览器表单上传失败：HTTP {upload_response.status}。",
            )
            metadata = upload_capture.get("body")
            require(isinstance(metadata, dict), f"上传响应格式无效：{metadata!r}")
            model_id = metadata.get("model_id")
            require(type(model_id) is int and model_id > 0, f"上传响应缺少有效模型编号：{metadata!r}")

            model_directory = files_root / str(model_id)
            buffer_path = model_directory / BUFFER_PATH
            image_path = model_directory / IMAGE_PATH
            buffer_path.parent.mkdir(parents=True)
            image_path.parent.mkdir(parents=True)
            buffer_path.write_bytes(buffer_bytes)
            image_path.write_bytes(image_bytes)

            with page.expect_popup() as popup_info:
                page.get_by_role("link", name="单独打开 glTF 预览").click()
            preview = popup_info.value
            preview.set_default_timeout(15_000)
            expected_path = f"/gltf-preview.html?model={model_id}"
            expect(preview).to_have_url(base_url + expected_path)
            states: dict[str, object] = {"complete": inspect_preview_state(preview, missing=False)}
            print("浏览器预览完整状态：ready，Mesh/Material/Texture = 1/1/1。", flush=True)

            parked_image = temporary_root / "browser-parked-albedo.png"
            image_path.rename(parked_image)
            preview.reload(wait_until="domcontentloaded")
            states["missing"] = inspect_preview_state(preview, missing=True)
            require(not image_path.exists(), "浏览器预览检查意外重新创建了缺失贴图。")
            print(f"浏览器预览缺件状态：blocked，明确列出 {IMAGE_PATH}，画布和统计隐藏。", flush=True)

            parked_image.rename(image_path)
            preview.reload(wait_until="domcontentloaded")
            states["restored"] = inspect_preview_state(preview, missing=False)
            require(states["restored"] == states["complete"], "补回贴图后浏览器预览未恢复到初始 ready 和 1/1/1 统计。")
            require(buffer_path.read_bytes() == buffer_bytes, "浏览器预览流程改写了几何 buffer。")
            require(image_path.read_bytes() == image_bytes, "浏览器预览流程改写了恢复后的贴图。")
            require(not any(failures.values()), f"浏览器或网络错误：{failures}")
            print("浏览器预览恢复状态：ready，计数恢复为 1/1/1；console、页面异常、HTTP 5xx 和外部请求均为零。", flush=True)
            print(f"Chromium：{executable}", flush=True)
        finally:
            browser.close()


def run_smoke() -> None:
    configured_tmpdir = os.environ.get("TMPDIR", "")
    require(bool(configured_tmpdir), "必须设置指向仓库外现有目录的 TMPDIR。")
    temporary_parent = Path(configured_tmpdir).expanduser().resolve()
    require(temporary_parent.is_dir(), f"TMPDIR 不是已存在的目录：{temporary_parent}")
    require(
        not temporary_parent.is_relative_to(ROOT),
        f"TMPDIR 必须位于仓库外：{temporary_parent}",
    )

    with tempfile.TemporaryDirectory(prefix="spatial-asset-ci-recovery-", dir=temporary_parent) as name:
        temporary_root = Path(name)
        working_directory = temporary_root / "cli-workdir"
        model_directory = temporary_root / "model"
        buffer = model_directory / BUFFER_PATH
        image = model_directory / IMAGE_PATH
        model = model_directory / "scene.gltf"
        working_directory.mkdir()
        buffer.parent.mkdir(parents=True)
        image.parent.mkdir(parents=True)

        buffer_bytes = struct.pack(
            "<9f6f3H", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2
        ) + b"\x00\x00"
        model_bytes = (
            json.dumps(triangle_document(len(buffer_bytes)), ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        image_bytes = png_bytes()
        model.write_bytes(model_bytes)
        buffer.write_bytes(buffer_bytes)
        image.write_bytes(image_bytes)

        complete = inspect(model, working_directory, temporary_root, 0)
        require_state(complete, "present", missing=False)
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        print("资源齐全：退出码 0，buffer 与贴图均为 present，模型已关联材质及贴图。", flush=True)

        parked_image = temporary_root / "parked-albedo.png"
        image.rename(parked_image)
        missing = inspect(model, working_directory, temporary_root, 1)
        require_state(missing, "missing", missing=True)
        repair_items = missing.get("repair_items")
        expected_repair_items = [
            {"model": str(model), "uri": IMAGE_PATH, "expected_path": str(image)}
        ]
        require(
            repair_items == expected_repair_items,
            f"修复清单应为 {expected_repair_items!r}，实际为 {repair_items!r}。",
        )
        repair_text = missing.get("repair_text")
        expected_repair_lines = {f"模型：{model}", f"引用 URI：{IMAGE_PATH}", f"预期路径：{image}"}
        require(
            isinstance(repair_text, str) and expected_repair_lines.issubset(repair_text.splitlines()),
            f"中文修复说明未准确列出模型、引用 URI 和预期路径：{repair_text!r}",
        )
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        print(f"移走贴图：退出码 1，{BUFFER_PATH} 仍为 present。", flush=True)
        print(missing["missing_text"], flush=True)

        parked_image.rename(image)
        require(image.read_bytes() == image_bytes, "移回贴图后内容与原始字节不一致。")
        restored = inspect(model, working_directory, temporary_root, 0)
        require_state(restored, "present", missing=False)
        require_model_links(model, model_bytes, buffer, buffer_bytes)
        require(restored == complete, "恢复后的检查结果未与初始完整状态一致。")
        print(
            f"修复后：退出码 0，{IMAGE_PATH} 与 {BUFFER_PATH} 均为 present，"
            "未发现缺失文件，模型/材质关联保持不变。",
            flush=True,
        )
        run_api_smoke(temporary_root, model_bytes, buffer_bytes, image_bytes)
        run_browser_smoke(temporary_root, model_bytes, buffer_bytes, image_bytes)


def main() -> int:
    try:
        run_smoke()
    except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"失败诊断：{exc}", file=sys.stderr)
        return 1
    print("空间资产 CI 恢复 smoke 通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
