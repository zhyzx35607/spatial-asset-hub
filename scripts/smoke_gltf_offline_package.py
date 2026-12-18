#!/usr/bin/env python3
"""使用现有 Chromium 端到端验证 glTF 离线 ZIP 打包与缺件拒绝。"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from struct import pack
from urllib.error import URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-A105-001"
BUFFER_PATH = "geometry/triangle.bin"
IMAGE_PATH = "textures/pbr/albedo.png"
UNRELATED_PATH = "unrelated/notes.txt"
UNRELATED_BYTES = b"must not appear in the glTF offline package"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def directory_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256(path.read_bytes())
        for path in sorted(root.rglob("*")) if path.is_file()
    }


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
        "asset": {"version": "2.0", "generator": "spatial-asset-hub offline package smoke"},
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
        "images": [{"uri": IMAGE_PATH}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": True}],
    }
    source.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {BUFFER_PATH: buffer, IMAGE_PATH: png_bytes()}


def attach_monitors(context, failures: dict[str, list[str]], base_url: str,
                    events: list[dict[str, object]]) -> None:
    def record(event: str, **details: object) -> None:
        events.append({"at": datetime.now(UTC).isoformat(), "event": event, **details})

    def watch_console(message) -> None:
        record("console", level=message.type, text=message.text, location=message.location)
        if message.type == "error":
            failures["console_errors"].append(message.text)

    def watch_page_error(error) -> None:
        failures["page_errors"].append(str(error))
        record("pageerror", text=str(error))

    def watch_response(response) -> None:
        path = urlsplit(response.url).path
        record("response", status=response.status, method=response.request.method, path=path)
        if response.status >= 500:
            failures["server_errors"].append(f"{response.status} {response.request.method} {path}")

    def watch_failed_request(request) -> None:
        failure = f"{request.method} {request.url}: {request.failure}"
        failures["request_failures"].append(failure)
        record("requestfailed", text=failure)

    def watch_page(page) -> None:
        page.on("console", watch_console)
        page.on("pageerror", watch_page_error)
        page.on("request", lambda request: record(
            "request", method=request.method, path=urlsplit(request.url).path,
        ))
        page.on("response", watch_response)
        page.on("requestfailed", watch_failed_request)
        page.on("download", lambda download: record("download", filename=download.suggested_filename))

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
    endpoint = f"/api/assets/{ASSET_ID}/model"
    page.evaluate(
        """expectedPath => {
          const key = "__gltfOfflinePackageSmokeUpload";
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
        endpoint,
    )
    with page.expect_response(
        lambda response: urlsplit(response.url).path == endpoint and response.request.method == "PUT"
    ) as response_info:
        with page.expect_navigation(wait_until="load"):
            form.locator('button[type="submit"]').click()
    response = response_info.value
    require(response.status == 200, f"模型上传失败，HTTP {response.status}。")
    metadata = page.evaluate(
        """() => {
          const key = "__gltfOfflinePackageSmokeUpload";
          const value = localStorage.getItem(key);
          localStorage.removeItem(key);
          return value ? JSON.parse(value) : null;
        }"""
    )
    require(isinstance(metadata, dict), f"模型上传响应格式无效：{metadata}")
    page.locator("#asset-model-form").wait_for(state="visible")
    return metadata


def model_original_hash(context, download_url: str) -> str:
    response = context.request.get(download_url)
    require(response.status == 200, f"模型原文件下载失败，HTTP {response.status}。")
    return sha256(response.body())


def offline_action(page):
    from playwright.sync_api import expect

    action = page.locator("#model-offline-package")
    expect(action).to_be_visible()
    expect(action).to_be_enabled()
    return action


def inspect_package(zip_path: Path, expected_files: dict[str, bytes], original: bytes) -> dict[str, object]:
    extracted = Path(tempfile.mkdtemp(prefix="extracted-", dir=zip_path.parent)).resolve()
    with ZipFile(zip_path) as archive:
        corrupt = archive.testzip()
        require(corrupt is None, f"下载 ZIP 校验失败，首个损坏成员：{corrupt}")
        require(len(archive.namelist()) == len(set(archive.namelist())), "ZIP 含有重复成员名。")
        for member in archive.infolist():
            path = PurePosixPath(member.filename)
            require(not path.is_absolute() and ".." not in path.parts and "\\" not in member.filename,
                    f"ZIP 含有不安全成员路径：{member.filename}")
            require(not stat.S_ISLNK(member.external_attr >> 16), f"ZIP 含有符号链接：{member.filename}")
            require(extracted.joinpath(*path.parts).resolve().is_relative_to(extracted),
                    f"ZIP 成员越出解压目录：{member.filename}")
        archive.extractall(extracted)
        names = [name for name in archive.namelist() if not name.endswith("/")]
        gltf_names = [name for name in names if name.casefold().endswith(".gltf")]
        require(len(gltf_names) == 1, f"ZIP 应恰含一个 glTF 主文件，实际为：{gltf_names}")
        main_name = gltf_names[0]
        main_path = extracted.joinpath(*PurePosixPath(main_name).parts)
        require(main_path.read_bytes() == original, "ZIP 中主模型文件与上传的原始 glTF 字节不符。")
        try:
            document = json.loads(main_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AssertionError(f"ZIP 中 glTF 无法解析：{error}") from error
        require(isinstance(document, dict), "ZIP 中 glTF 根值不是 JSON 对象。")

        resolved_uris: list[dict[str, str]] = []
        gltf_parent = posixpath.dirname(main_name)
        for collection_name in ("buffers", "images"):
            collection = document.get(collection_name, [])
            require(isinstance(collection, list), f"glTF {collection_name} 字段不是数组。")
            for index, resource in enumerate(collection):
                if not isinstance(resource, dict) or not isinstance(resource.get("uri"), str):
                    continue
                uri = resource["uri"]
                parsed = urlsplit(uri)
                if parsed.scheme or parsed.netloc or uri.startswith("//"):
                    require(parsed.scheme == "data", f"离线 glTF 含有非内嵌外部 URI：{uri}")
                    continue
                relative = unquote(parsed.path)
                if not relative:
                    continue
                member = posixpath.normpath(posixpath.join(gltf_parent, relative))
                require(member != ".." and not member.startswith("../") and not member.startswith("/"),
                        f"glTF 本地 URI 越出 ZIP 根目录：{uri}")
                require(member in names, f"ZIP 中 glTF 本地 URI 无法解析：{uri} -> {member}")
                target = main_path.parent.joinpath(*PurePosixPath(relative).parts).resolve()
                require(target.is_relative_to(extracted), f"解压后的 glTF URI 越出目录：{uri}")
                require(target.is_file(), f"解压后的 glTF URI 文件不存在：{uri}")
                content = target.read_bytes()
                expected = expected_files.get(relative)
                require(expected is not None, f"测试 glTF 引用了非预期本地 URI：{uri}")
                require(content == expected, f"URI 文件字节不符：{uri} -> {member}")
                resolved_uris.append({
                    "kind": collection_name, "index": str(index), "uri": uri,
                    "zip_member": member, "sha256": sha256(content),
                })

        require(
            {item["uri"] for item in resolved_uris} == set(expected_files),
            f"ZIP 中 glTF 的本地 URI 集合不符：{resolved_uris}",
        )
        expected_members = {main_name} | {item["zip_member"] for item in resolved_uris}
        require(set(names) == expected_members, f"ZIP 含有未被 glTF 引用的文件：{set(names) - expected_members}")
        require(not any("unrelated" in name.casefold() for name in names), "无关资产进入了 ZIP。")
        require(all(extracted.joinpath(*PurePosixPath(name).parts).read_bytes() != UNRELATED_BYTES for name in names),
                "ZIP 成员包含无关资产的原始字节。")
        return {
            "members": names, "gltf_member": main_name,
            "extracted_directory": str(extracted), "resolved_local_uris": resolved_uris,
        }


def verify(output: Path, temp_parent: Path) -> dict[str, object]:
    failures: dict[str, list[str]] = {
        "console_errors": [], "page_errors": [], "server_errors": [], "external_requests": [], "request_failures": [],
    }
    events: list[dict[str, object]] = []
    report: dict[str, object] = {
        "started_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "asset_id": ASSET_ID,
        "output_directory": str(output),
        "browser_errors": failures,
    }
    page = None
    try:
        from playwright.sync_api import expect, sync_playwright

        static_dir = Path(os.environ.get("SMOKE_STATIC_DIR", ROOT / "frontend/dist")).expanduser().resolve()
        require((static_dir / "index.html").is_file(), f"缺少既有前端构建：{static_dir}；可通过 SMOKE_STATIC_DIR 指定。")
        username = "gltf-offline-package-smoke-admin"
        password = secrets.token_urlsafe(32)
        with tempfile.TemporaryDirectory(prefix="gltf-offline-package-work-", dir=temp_parent) as temporary:
            work = Path(temporary)
            source = work / "offline-triangle.gltf"
            fixture = create_fixture(source)
            original = source.read_bytes()
            original_hash = sha256(original)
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
                    context = browser.new_context(base_url=base_url, viewport={"width": 1440, "height": 1100}, accept_downloads=True)
                    attach_monitors(context, failures, base_url, events)
                    page = context.new_page()
                    page.set_default_timeout(15_000)
                    try:
                        page.goto(f"{base_url}/auth/login?{urlencode({'next': f'/assets/{ASSET_ID}'})}")
                        page.get_by_label("账号").fill(username)
                        page.get_by_label("密码").fill(password)
                        page.get_by_role("button", name="登录", exact=True).click()
                        expect(page).to_have_url(f"{base_url}/assets/{ASSET_ID}")
                        page.locator("#asset-model-form").wait_for(state="visible")

                        metadata = upload_model(page, source)
                        model_id = int(str(metadata["download_url"]).split("/")[-2])
                        files = files_root / str(model_id)
                        for relative, content in fixture.items():
                            target = files / relative
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(content)
                        unrelated = files / UNRELATED_PATH
                        unrelated.parent.mkdir(parents=True, exist_ok=True)
                        unrelated.write_bytes(UNRELATED_BYTES)
                        before_files = directory_hashes(files)
                        require(before_files == {
                            **{path: sha256(content) for path, content in fixture.items()},
                            UNRELATED_PATH: sha256(UNRELATED_BYTES),
                        }, "打包前依赖目录与测试夹具不符。")

                        before_hash = model_original_hash(context, str(metadata["download_url"]))
                        require(before_hash == original_hash, "上传后的模型原文件哈希与临时源文件不符。")
                        endpoint = f"/api/asset-models/{model_id}/offline-package"
                        downloads = []
                        page.on("download", lambda download: downloads.append(download.suggested_filename))
                        with page.expect_response(lambda response: urlsplit(response.url).path == endpoint) as response_info:
                            with page.expect_download() as download_info:
                                offline_action(page).click()
                        package_response = response_info.value
                        require(package_response.status == 200, f"离线包下载失败，HTTP {package_response.status}。")
                        require(package_response.headers.get("content-type", "").startswith("application/zip"),
                                "离线包响应不是 application/zip。")
                        require(package_response.headers.get("cache-control") == "private, no-store", "离线包不应缓存。")
                        package_download = download_info.value
                        zip_path = output / "offline-package.zip"
                        package_download.save_as(str(zip_path))
                        require(package_download.suggested_filename.casefold().endswith(".zip"),
                                f"下载文件名不是 ZIP：{package_download.suggested_filename}")
                        archive_evidence = inspect_package(zip_path, fixture, original)
                        require(model_original_hash(context, str(metadata["download_url"])) == original_hash,
                                "下载离线包后模型原始文件哈希发生变化。")
                        after_files = directory_hashes(files)
                        require(after_files == before_files, "下载离线包修改了依赖目录或无关资产。")
                        require(sha256(source.read_bytes()) == original_hash, "下载离线包修改了上传源文件。")
                        page.screenshot(path=str(output / "01-package-downloaded.png"), full_page=True)

                        texture = files / IMAGE_PATH
                        texture.unlink()
                        missing_files = directory_hashes(files)
                        require(missing_files == {path: digest for path, digest in before_files.items() if path != IMAGE_PATH},
                                "移走贴图后的依赖目录状态不符。")
                        before_rejection_downloads = len(downloads)
                        before_rejection_package_requests = sum(
                            event["event"] == "request" and event.get("path") == endpoint for event in events
                        )
                        dependencies_endpoint = f"/api/asset-models/{model_id}/dependencies"
                        with page.expect_response(
                            lambda response: urlsplit(response.url).path == dependencies_endpoint
                        ) as preflight_info:
                            offline_action(page).click()
                        preflight = preflight_info.value
                        require(preflight.status == 200, f"缺件预检查失败，HTTP {preflight.status}。")
                        preflight_payload = preflight.json()
                        require(preflight_payload.get("missing_files") == [IMAGE_PATH],
                                f"预检查未指出缺失贴图：{preflight_payload}")
                        expect(page.locator("#model-offline-package-errors")).to_be_visible()
                        expect(page.locator("#model-offline-package-error-summary")).to_contain_text("缺失")
                        expect(page.locator("#model-dependencies-missing-list li")).to_have_text([IMAGE_PATH])
                        expect(page.locator("#model-offline-package")).to_be_enabled()
                        page.wait_for_timeout(250)
                        require(len(downloads) == before_rejection_downloads, "缺失贴图时页面仍触发了文件下载。")
                        after_rejection_package_requests = sum(
                            event["event"] == "request" and event.get("path") == endpoint for event in events
                        )
                        require(after_rejection_package_requests == before_rejection_package_requests,
                                "缺失贴图时页面未通过预检查，仍请求了离线包接口。")
                        page.screenshot(path=str(output / "02-missing-texture-rejected.png"), full_page=True)

                        rejected = context.request.get(endpoint)
                        require(rejected.status == 409,
                                f"缺失贴图时 API 应以 HTTP 409 拒绝打包，实际为 {rejected.status}：{rejected.text()}")
                        rejected_payload = rejected.json()
                        require(rejected_payload.get("detail", {}).get("missing_files") == [IMAGE_PATH],
                                f"HTTP 409 响应未指出缺失贴图：{rejected_payload}")
                        require(rejected.headers.get("content-type", "").startswith("application/json"),
                                "缺件拒绝响应不是 JSON。")
                        require("content-disposition" not in rejected.headers, "缺件拒绝响应仍声明了下载附件。")
                        write_json(output / "missing-texture-api-response.json", {
                            "status": rejected.status, "headers": rejected.headers, "body": rejected_payload,
                        })
                        events.append({
                            "at": datetime.now(UTC).isoformat(), "event": "api_response",
                            "method": "GET", "path": endpoint, "status": rejected.status,
                        })
                        require(model_original_hash(context, str(metadata["download_url"])) == original_hash,
                                "缺件拒绝操作后模型原始文件哈希发生变化。")
                        after_missing_files = directory_hashes(files)
                        require(after_missing_files == missing_files, "缺件拒绝修改了依赖目录或无关资产。")
                        require(sha256(source.read_bytes()) == original_hash, "缺件拒绝修改了上传源文件。")
                        require(not any(failures.values()), f"浏览器或网络错误：{failures}")

                        report.update({
                            "status": "passed",
                            "model_id": model_id,
                            "source_sha256": original_hash,
                            "dependency_hashes": {
                                "before_package": before_files, "after_package": after_files,
                                "before_rejection": missing_files, "after_rejection": after_missing_files,
                            },
                            "offline_package": zip_path.name,
                            "offline_package_sha256": sha256(zip_path.read_bytes()),
                            "archive": archive_evidence,
                            "missing_texture_rejection": {
                                "http_status": rejected.status,
                                "response": rejected_payload,
                                "ui_preflight_http_status": preflight.status,
                                "ui_preflight_missing_files": preflight_payload["missing_files"],
                                "browser_package_requests": after_rejection_package_requests - before_rejection_package_requests,
                                "page_prompt_contains_missing_uri": True,
                                "download_rejected": True,
                            },
                            "checks": [
                                "通过正式应用详情页上传临时 glTF，并在真实 Chromium 浏览器点击离线包下载",
                                "ZIP 已安全解压，glTF 内全部本地缓冲和嵌套贴图 URI 均可解析且字节准确",
                                "与 glTF 无关的模型目录资产未进入离线 ZIP",
                                "贴图缺失时页面预检查提示缺件且不请求 ZIP，独立 API 请求返回 409",
                                "成功下载和缺件拒绝前后原始 glTF 与依赖目录 SHA-256 不变",
                                "console.error、pageerror、HTTP 5xx、请求失败和外部联网请求均为零",
                            ],
                        })
                    except Exception:
                        with suppress(Exception):
                            page.screenshot(path=str(output / "failure.png"), full_page=True, timeout=5000)
                        raise
                    finally:
                        context.close()
                finally:
                    browser.close()
        require(not any(failures.values()), f"浏览器或网络收尾错误：{failures}")
        return report
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        write_json(output / "browser-errors.json", failures)
        write_json(output / "browser-events.json", events)
        write_json(output / "report.json", report)


def main() -> None:
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    require(not temp_parent.is_relative_to(ROOT), "TMPDIR 必须位于仓库之外。")
    temp_parent.mkdir(parents=True, exist_ok=True)
    output = Path(os.environ.get("SMOKE_OUTPUT_DIR") or temp_parent / "gltf-offline-package-smoke").expanduser().resolve()
    require(output.is_relative_to(temp_parent) and not output.is_relative_to(ROOT), "烟测证据目录必须位于仓库外的 TMPDIR 内。")
    output.mkdir(parents=True, exist_ok=True)
    try:
        report = verify(output, temp_parent)
    except Exception as error:
        print(json.dumps({"status": "failed", "error": str(error), "report": str(output / "report.json")}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from error
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
