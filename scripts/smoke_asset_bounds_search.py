#!/usr/bin/env python3
"""真实启动应用，验证本地 GeoJSON 资产范围查询及原始记录。"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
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

ROOT = Path(__file__).resolve().parents[1]
BOUNDS = {"west": "120", "south": "30", "east": "121", "north": "31"}
INTERIOR_ID = "bounds-interior-point"
BOUNDARY_ID = "bounds-boundary-polygon"
DISTANT_ID = "bounds-distant-point"
UNKNOWN_ID = "bounds-unknown-geometry"


class ChineseParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def format_usage(self) -> str:
        return super().format_usage().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> None:
        message = message.replace("unrecognized arguments:", "无法识别的参数：")
        message = message.replace("expected one argument", "需要一个值")
        message = message.replace("argument ", "参数 ")
        self.print_usage(sys.stderr)
        self.exit(2, f"参数错误：{message}\n")


def parse_args() -> argparse.Namespace:
    parser = ChineseParser(
        description="构建前端、启动临时 FastAPI 服务，用真实 Chromium 验证空间资产范围查询。",
        epilog="需要已有前端依赖、后端 Python 依赖和 Playwright；仅复用现有浏览器，不下载。",
        add_help=False,
    )
    parser._optionals.title = "选项"
    parser.add_argument("-h", "--help", action="help", help="显示帮助并退出；不会构建或启动服务")
    parser.add_argument("--skip-build", action="store_true", help="复用 frontend/dist 中的构建产物")
    parser.add_argument("--output-dir", type=Path, metavar="目录", help="保存截图、日志和报告；默认在 TMPDIR 下新建目录")
    return parser.parse_args()


def stop_process(process: subprocess.Popen) -> None:
    """清理本脚本启动的进程组，包括构建工具可能派生的子进程。"""
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        elif process.poll() is None:
            process.terminate()
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=5)


def build_frontend(env: dict[str, str], output_dir: Path) -> None:
    if not (ROOT / "frontend/node_modules").is_dir():
        raise RuntimeError("缺少 frontend/node_modules，请先准备前端依赖。")
    log_path = output_dir / "frontend-build.log"
    print(f"正在构建前端，日志：{log_path}", flush=True)
    build_env = dict(env)
    # 本烟测需要真实 API 模式，与 GitHub Pages 的静态沙盒构建相同入口不同配置。
    build_env.pop("GITHUB_ACTIONS", None)
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            ["npm", "run", "build"], cwd=ROOT / "frontend", env=build_env,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            try:
                return_code = process.wait(timeout=600)
            except subprocess.TimeoutExpired as error:
                raise RuntimeError(f"前端构建超时，请查看日志：{log_path}") from error
            if return_code:
                raise RuntimeError(f"前端构建失败（退出码 {return_code}），请查看日志：{log_path}")
        finally:
            stop_process(process)


@contextmanager
def running_app(env: dict[str, str], log_path: Path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"应用启动失败，请查看日志：{log_path}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise RuntimeError(f"等待应用启动超时，请查看日志：{log_path}")
            print("临时服务已启动，正在执行浏览器验收。", flush=True)
            yield base_url
        finally:
            stop_process(process)


def cached_chromium(playwright) -> Path:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or os.environ.get("SMOKE_CHROMIUM")
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise RuntimeError("指定的 Chromium 可执行文件不存在或不可执行。")
        return path
    expected = Path(playwright.chromium.executable_path)
    if expected.is_file():
        return expected
    roots = [expected.parents[2]]
    cache_override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if cache_override and cache_override != "0":
        roots.append(Path(cache_override).expanduser())
    roots.append(Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright")
    patterns = (
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium_headless_shell-*/chrome-linux/headless_shell",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
    )
    candidates = {
        path for root in roots for pattern in patterns for path in root.glob(pattern)
        if path.is_file() and os.access(path, os.X_OK)
    }
    if not candidates:
        raise RuntimeError("未找到已有 Chromium 缓存；请提供 PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH。本脚本不会下载浏览器。")
    return sorted(candidates, reverse=True)[0]


def fixture_collection() -> dict:
    def feature(asset_id: str, name: str, geometry: dict | None) -> dict:
        return {"type": "Feature", "properties": {"asset_id": asset_id, "name": name}, "geometry": geometry}

    return {
        "type": "FeatureCollection",
        "features": [
            feature(INTERIOR_ID, "范围内监测点", {"type": "Point", "coordinates": [120.4, 30.4]}),
            feature(BOUNDARY_ID, "边界接触设备区", {"type": "Polygon", "coordinates": [[
                [121, 30.4], [121.2, 30.4], [121.2, 30.6], [121, 30.6], [121, 30.4],
            ]]}),
            feature(DISTANT_ID, "范围外监测点", {"type": "Point", "coordinates": [123, 33]}),
            feature(UNKNOWN_ID, "待补充空间信息的资产", None),
        ],
    }


def attach_monitors(context, failures: dict[str, list[str]]) -> None:
    def watch_page(page) -> None:
        page.on("console", lambda message: failures["console_errors"].append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: failures["page_errors"].append(str(error)))

    context.on("page", watch_page)
    context.on("response", lambda response: failures["http_5xx"].append(
        f"{response.status} {response.request.method} {urlsplit(response.url).path}"
    ) if response.status >= 500 else None)


def verify_browser(playwright, env: dict[str, str], work_dir: Path, output_dir: Path, report: dict) -> None:
    from playwright.sync_api import expect

    fixture = fixture_collection()
    fixture_path = work_dir / "bounds-fixture.geojson"
    fixture_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    by_id = {feature["properties"]["asset_id"]: feature for feature in fixture["features"]}
    executable = cached_chromium(playwright)
    report["browser"] = {"engine": "Chromium", "executable": str(executable)}
    browser = playwright.chromium.launch(headless=True, executable_path=str(executable), env=env)
    context = None
    page = None
    try:
        context = browser.new_context(viewport={"width": 1440, "height": 1100}, locale="zh-CN")
        attach_monitors(context, report["browser_errors"])
        page = context.new_page()
        page.set_default_timeout(30_000)

        def screenshot(filename: str) -> None:
            path = output_dir / filename
            page.screenshot(path=str(path), full_page=True)
            report["screenshots"].append(str(path))

        def apply_bounds(bounds: dict[str, str]) -> None:
            for key, value in bounds.items():
                page.get_by_test_id(f"asset-bounds-{key}").fill(value)
            page.get_by_test_id("asset-bounds-apply").click()

        def assert_counts(match: int, outside: int, unknown: int) -> None:
            summary = page.get_by_test_id("asset-bounds-summary")
            for name, value in (("match", match), ("outside", outside), ("unknown", unknown)):
                expect(page.get_by_test_id(f"asset-results-{name}-count")).to_have_text(str(value))
                expect(summary).to_have_attribute(f"data-{name}-count", str(value))

        def assert_unapplied(unknown: int) -> None:
            summary = page.get_by_test_id("asset-bounds-summary")
            expect(summary).to_contain_text("尚未应用范围查询")
            for name in ("match", "outside"):
                expect(summary).to_have_attribute(f"data-{name}-count", "")
                expect(page.get_by_test_id(f"asset-results-{name}-count")).to_have_count(0)
            expect(summary).to_have_attribute("data-unknown-count", str(unknown))
            expect(page.get_by_test_id("asset-results-unknown-count")).to_have_text(str(unknown))

        def assert_card_ids(region, ids: set[str]) -> None:
            cards = region.locator('article[data-testid^="asset-card-"]')
            expect(cards).to_have_count(len(ids))
            actual = {test_id.removeprefix("asset-card-") for test_id in cards.evaluate_all("elements => elements.map(element => element.dataset.testid)")}
            if actual != ids:
                raise AssertionError(f"结果记录不符：预期 {sorted(ids)}，实际 {sorted(actual)}")

        def assert_map_ids(ids: set[str]) -> None:
            features = page.get_by_test_id("asset-map").locator(".map-feature[data-asset-id]")
            expect(features).to_have_count(len(ids))
            actual = set(features.evaluate_all("elements => elements.map(element => element.dataset.assetId)"))
            if actual != ids:
                raise AssertionError(f"地图记录不符：预期 {sorted(ids)}，实际 {sorted(actual)}")

        def open_original(asset_id: str) -> None:
            page.get_by_test_id(f"asset-card-{asset_id}").locator(".asset-card-main").click()
            panel = page.get_by_test_id("source-record")
            expect(panel.get_by_role("heading", name=by_id[asset_id]["properties"]["name"], exact=True)).to_be_visible()
            details = panel.locator("details.raw-record")
            if details.get_attribute("open") is None:
                details.locator("summary").click()
            raw_record = panel.locator("pre")
            expect(raw_record).to_be_visible()
            if json.loads(raw_record.inner_text()) != by_id[asset_id]:
                raise AssertionError(f"打开的原始 GeoJSON 与导入记录不符：{asset_id}")

        with running_app(env, output_dir / "app.log") as base_url:
            page.goto(f"{base_url}/auth/login?next=/")
            page.get_by_label("账号").fill("asset-bounds-smoke-admin")
            page.get_by_label("密码").fill(env["SMOKE_LOGIN_PASSWORD"])
            page.get_by_role("button", name="登录", exact=True).click()
            expect(page).to_have_url(base_url + "/")
            page.get_by_test_id("map-shortlist-tab").click()
            page.get_by_test_id("asset-file-input").set_input_files(str(fixture_path))
            main_results = page.get_by_test_id("asset-results-intersecting")
            unknown_results = page.get_by_test_id("asset-results-unknown")
            assert_unapplied(1)
            assert_card_ids(main_results, {INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            assert_card_ids(unknown_results, {UNKNOWN_ID})
            assert_map_ids({INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            report["checks"].append("通过本地 GeoJSON 上传四条记录，含 geometry:null，未应用范围时显示三条可定位和一条空间未知记录")

            apply_bounds(BOUNDS)
            assert_counts(2, 1, 1)
            assert_card_ids(main_results, {INTERIOR_ID, BOUNDARY_ID})
            assert_card_ids(unknown_results, {UNKNOWN_ID})
            assert_map_ids({INTERIOR_ID, BOUNDARY_ID})
            expect(page.get_by_test_id(f"asset-card-{DISTANT_ID}")).to_have_count(0)
            report["classification"] = {"bounds": BOUNDS, "intersecting": [INTERIOR_ID, BOUNDARY_ID], "outside": [DISTANT_ID], "unknown": [UNKNOWN_ID]}
            report["checks"].append("WGS84/CRS84 经度纬度范围查询精确分为相交 2、范围外 1、空间未知 1；接触东边界的多边形被计入")
            open_original(INTERIOR_ID)
            screenshot("01-范围查询结果.png")
            open_original(BOUNDARY_ID)
            report["checks"].append("从两个相交结果打开原始记录，内容与导入的 Point 和边界 Polygon 完全一致")

            open_original(UNKNOWN_ID)
            expect(unknown_results).to_contain_text("未知")
            screenshot("02-空间未知原始记录.png")
            report["checks"].append("空间未知记录单独展示、未在地图伪造位置，仍可打开 geometry:null 的原始记录")

            apply_bounds({**BOUNDS, "west": "122"})
            expect(page.get_by_test_id("asset-bounds-error")).to_contain_text("西界经度必须小于东界经度")
            assert_unapplied(1)
            assert_card_ids(main_results, {INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            assert_card_ids(unknown_results, {UNKNOWN_ID})
            assert_map_ids({INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            report["checks"].append("编辑输入撤销旧查询；西经度大于东经度时显示中文错误，全部可定位及空间未知记录仍可查看")

            page.get_by_test_id("asset-bounds-clear").click()
            for key in BOUNDS:
                expect(page.get_by_test_id(f"asset-bounds-{key}")).to_have_value("")
            expect(page.get_by_test_id("asset-bounds-error")).to_have_count(0)
            assert_unapplied(1)
            assert_card_ids(main_results, {INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            assert_card_ids(unknown_results, {UNKNOWN_ID})
            assert_map_ids({INTERIOR_ID, BOUNDARY_ID, DISTANT_ID})
            report["checks"].append("清空范围后四个输入重置，三条可定位记录恢复，空间未知仍单列")

            apply_bounds({"west": "110", "south": "20", "east": "111", "north": "21"})
            assert_counts(0, 3, 1)
            assert_card_ids(main_results, set())
            assert_card_ids(unknown_results, {UNKNOWN_ID})
            assert_map_ids(set())
            screenshot("03-无相交结果.png")
            report["checks"].append("无相交结果时计数为 0/3/1，空间未知不会被误算成范围外")
            apply_bounds(BOUNDS)
            assert_counts(2, 1, 1)
            page.wait_for_load_state("networkidle")
    except Exception:
        if page is not None and not page.is_closed():
            try:
                path = output_dir / "失败现场.png"
                page.screenshot(path=str(path), full_page=True, timeout=5000)
                report["screenshots"].append(str(path))
            except Exception:
                pass
        raise
    finally:
        try:
            if context is not None:
                context.close()
        finally:
            browser.close()


def main() -> int:
    args = parse_args()
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    temporary_root.mkdir(parents=True, exist_ok=True)
    # Playwright 驱动自身的临时目录也必须留在指定的临时根目录。
    os.environ["TMPDIR"] = str(temporary_root)
    output_dir = args.output_dir.expanduser().resolve() if args.output_dir else Path(tempfile.mkdtemp(prefix="asset-bounds-search-", dir=temporary_root))
    output_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "status": "failed", "verified_at": datetime.now(UTC).isoformat(),
        "application": "真实 FastAPI、临时 SQLite、生产构建 Vue 前端、本地 GeoJSON",
        "build_skipped": args.skip_build, "output_dir": str(output_dir),
        "checks": [], "screenshots": [],
        "browser_errors": {"console_errors": [], "page_errors": [], "http_5xx": []},
    }
    password = secrets.token_urlsafe(32)
    try:
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory(prefix="asset-bounds-private-", dir=temporary_root) as temporary:
            work_dir = Path(temporary)
            env = {
                **os.environ, "TMPDIR": str(temporary_root), "PYTHONDONTWRITEBYTECODE": "1",
                "npm_config_cache": str(work_dir / "npm-cache"),
                "SPATIAL_HUB_DB_PATH": str(work_dir / "bounds.sqlite3"),
                "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
                "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps({"asset-bounds-smoke-admin": {"password": password, "role": "admin"}}),
                "SPATIAL_HUB_COOKIE_SECURE": "false", "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
                "SMOKE_LOGIN_PASSWORD": password,
            }
            if args.skip_build:
                print("复用已构建前端。", flush=True)
            else:
                build_frontend(env, output_dir)
            if not (ROOT / "frontend/dist/index.html").is_file():
                raise RuntimeError("缺少 frontend/dist/index.html，请去掉 --skip-build 先构建前端。")
            with sync_playwright() as playwright:
                verify_browser(playwright, env, work_dir, output_dir, report)
        if any(report["browser_errors"].values()):
            raise AssertionError("捕获到浏览器控制台错误、页面异常或 HTTP 5xx，请查看报告。")
        report["status"] = "passed"
    except ImportError as error:
        report["error"] = f"缺少 Python 依赖（{error}），请使用已准备 Playwright 和后端依赖的环境。"
    except Exception as error:
        report["error"] = str(error).replace(password, "[已隐藏]")
    finally:
        report["error_counts"] = {name: len(errors) for name, errors in report["browser_errors"].items()}
        report_path = output_dir / "report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"验收报告：{report_path}", flush=True)
        for screenshot in report["screenshots"]:
            print(f"截图：{screenshot}", flush=True)
    if report["status"] != "passed":
        print(f"烟测失败：{report.get('error', '请查看报告。')}", file=sys.stderr)
        return 1
    print("烟测通过：范围相交、边界接触、范围外排除、空间未知、原始记录、无效输入和清空已验证；控制台错误、页面异常、HTTP 5xx 均为 0。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
