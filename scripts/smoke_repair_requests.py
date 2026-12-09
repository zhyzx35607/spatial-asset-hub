#!/usr/bin/env python3
"""启动独立演示应用，以真实浏览器验证设备报修、处理和重启回看。"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ASSET_ID = "EQ-STK-101-005"
ASSET_PATH = f"/assets/{ASSET_ID}"
DESCRIPTION = "投影设备运行十分钟后出现间歇性异响，请检查散热风扇。"
PROGRESS_NOTE = "已检查电源，正在清理散热风扇并安排试运行。"
COMPLETION_NOTE = "已清理风扇并连续试运行一小时，设备恢复正常。"
USERS = {
    "demo-admin": {"password": "demo-admin-pass-local-only", "role": "admin"},
    "demo-user1": {"password": "demo-user1-pass-local-only", "role": "requester"},
}


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage:", "用法：").replace("options:", "可选参数：")


@contextmanager
def running_app(port: int, env: dict[str, str], log_path: Path, retained_log_path: Path):
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("a", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        failed = False
        try:
            # 留足共享 CI/开发机上的冷启动时间；失败日志会复制到输出目录供定位。
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AssertionError(f"应用启动失败。{log_path.read_text(encoding='utf-8')[-2000:]}")
                try:
                    with urlopen(f"{base_url}/api/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except (URLError, TimeoutError):
                    time.sleep(0.2)
            else:
                raise AssertionError("等待应用启动超时。")
            yield base_url
        except BaseException:
            failed = True
            raise
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if log_path.is_file():
                retained_log_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(log_path, retained_log_path)
                if failed:
                    print(f"应用启动日志已保留至 {retained_log_path}。", file=sys.stderr)
                    print(log_path.read_text(encoding="utf-8")[-4000:], file=sys.stderr)


def api(context, method: str, path: str, payload: dict | None = None):
    response = context.request.fetch(path, method=method, data=payload)
    assert response.ok, f"{method} {path} 请求失败，HTTP {response.status}，{response.text()}"
    return response.json()


def login(context, base_url: str, username: str, next_path: str):
    from playwright.sync_api import expect

    page = context.new_page()
    page.goto(f"{base_url}/auth/login?{urlencode({'next': next_path})}")
    page.get_by_label("账号").fill(username)
    page.get_by_label("密码").fill(USERS[username]["password"])
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(base_url + next_path)
    assert api(context, "GET", "/auth/me") == {"username": username, "role": USERS[username]["role"]}
    return page


def asset_state(context) -> dict:
    return {
        "设备": api(context, "GET", f"/api/assets/{ASSET_ID}"),
        "借还": api(context, "GET", f"/api/equipment-checkout/assets/{ASSET_ID}"),
        "预约": api(context, "GET", f"/api/equipment-reservations/assets/{ASSET_ID}/schedule"),
    }


def run(output_dir: Path) -> None:
    from playwright.sync_api import expect, sync_playwright

    assert (ROOT / "frontend/dist/index.html").is_file(), "请先在 frontend 目录运行 npm ci 与 npm run build。"
    output_dir.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    # 演示数据库与日志随本次验证清理，全部保留在工作区内。
    with tempfile.TemporaryDirectory(prefix=".smoke-repairs-", dir=ROOT) as temp_dir:
        work_dir = Path(temp_dir)
        env = {
            **os.environ,
            "SPATIAL_HUB_DB_PATH": str(work_dir / "smoke.db"),
            "SPATIAL_HUB_SESSION_SECRET": secrets.token_hex(32),
            "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(USERS),
            "SPATIAL_HUB_COOKIE_SECURE": "false",
            "SPATIAL_HUB_STATIC_DIR": str(ROOT / "frontend/dist"),
        }
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
            )
            try:
                requester = browser.new_context(base_url=base_url, viewport={"width": 1280, "height": 900})
                manager = browser.new_context(base_url=base_url, viewport={"width": 1440, "height": 1000})
                with running_app(port, env, work_dir / "app.log", output_dir / "app-startup.log"):
                    manager_page = login(manager, base_url, "demo-admin", "/")
                    requester_page = login(requester, base_url, "demo-user1", ASSET_PATH)

                    # 先保留真实非空借出与预约，随后逐项核对报修没有改写它们。
                    api(manager, "PUT", f"/api/equipment-reservations/assets/{ASSET_ID}/settings", {"enabled": True})
                    start = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
                    api(requester, "POST", f"/api/equipment-reservations/assets/{ASSET_ID}/reservations", {
                        "starts_at": start.isoformat(),
                        "ends_at": (start + timedelta(hours=1)).isoformat(),
                        "purpose": "报修前已有的课程演示预约",
                    })
                    due_date = (start.date() + timedelta(days=7)).isoformat()
                    api(manager, "POST", f"/api/equipment-checkout/assets/{ASSET_ID}/checkout", {
                        "borrower": "demo-user1", "handled_by": "demo-admin", "due_date": due_date,
                        "handoff_note": "报修前已有的设备借出记录",
                    })
                    original = asset_state(requester)
                    assert original["借还"]["current_loan"], "原借出记录为空。"
                    assert len(original["预约"]["reservations"]) == 1, "原预约记录没有保存。"

                    requester_page.reload()
                    requester_page.get_by_label("故障描述").fill(DESCRIPTION)
                    requester_page.get_by_role("button", name="提交报修", exact=True).click()
                    expect(requester_page.locator("#repair-request-result")).to_contain_text("报修已提交")
                    record = requester_page.locator(".repair-request-record").filter(has_text=DESCRIPTION)
                    expect(record.get_by_role("heading")).to_contain_text("待处理")
                    expect(record.locator(".unfinished")).to_be_visible()
                    requester_page.screenshot(path=str(output_dir / "01-requester-submitted.png"), full_page=True)

                    manager_page.get_by_test_id("repair-requests-tab").click()
                    expect(manager_page.get_by_role("heading", name="设备报修处理")).to_be_visible()
                    room_filter = manager_page.get_by_label("按空间筛选报修")
                    status_filter = manager_page.get_by_label("按状态筛选报修")
                    room_id = original["设备"]["assigned_room_id"]
                    rooms = api(manager, "GET", "/api/rooms")
                    other_room = next(room for room in rooms if room["id"] != room_id)
                    row = manager_page.locator(".repair-request-center tbody tr").filter(has_text=DESCRIPTION)
                    room_filter.select_option(str(other_room["id"]))
                    expect(row).to_have_count(0)
                    room_filter.select_option(str(room_id))
                    status_filter.select_option("pending")
                    expect(row).to_be_visible()

                    row.get_by_label(f"{ASSET_ID} 的处理状态").select_option("in_progress")
                    row.get_by_label(f"{ASSET_ID} 的处理说明").fill(PROGRESS_NOTE)
                    row.get_by_role("button", name="保存进度").click()
                    expect(row).to_have_count(0)
                    status_filter.select_option("in_progress")
                    expect(row).to_contain_text("当前状态：处理中")
                    manager_page.screenshot(path=str(output_dir / "02-manager-processing.png"), full_page=True)
                    requester_page.reload()
                    expect(record.get_by_role("heading")).to_contain_text("处理中")
                    expect(record).to_contain_text(PROGRESS_NOTE)
                    expect(record.locator(".unfinished")).to_be_visible()

                    row.get_by_label(f"{ASSET_ID} 的处理状态").select_option("completed")
                    row.get_by_label(f"{ASSET_ID} 的处理说明").fill(COMPLETION_NOTE)
                    row.get_by_role("button", name="保存进度").click()
                    expect(row).to_have_count(0)
                    status_filter.select_option("completed")
                    expect(row).to_contain_text("当前状态：已完成")
                    row.get_by_text("查看处理记录（3）", exact=True).click()
                    expect(row).to_contain_text(PROGRESS_NOTE)
                    manager_page.screenshot(path=str(output_dir / "03-manager-completed.png"), full_page=True)
                    assert asset_state(requester) == original, "报修处理改变了原设备、借出或预约信息。"

                # 保持同一数据库和登录密钥，真正结束并重新启动应用进程。
                with running_app(port, env, work_dir / "app.log", output_dir / "app-startup.log"):
                    requester_page.reload()
                    expect(record.get_by_role("heading")).to_contain_text("已完成")
                    expect(record).to_contain_text(DESCRIPTION)
                    expect(record).to_contain_text(PROGRESS_NOTE)
                    expect(record).to_contain_text(COMPLETION_NOTE)
                    expect(record.locator("li")).to_have_count(3)
                    expect(record.locator(".unfinished")).to_have_count(0)
                    expect(requester_page.locator("main")).to_contain_text(due_date)
                    final_state = asset_state(requester)
                    assert final_state == original, "重启后原设备、借出或预约信息发生变化。"
                    repair = api(requester, "GET", f"/api/assets/{ASSET_ID}/repair-requests")[0]
                    assert repair["submitted_by"] == "demo-user1" and repair["handled_by"] == "demo-admin"
                    assert [item["status"] for item in repair["records"]] == ["pending", "in_progress", "completed"]
                    assert [item["note"] for item in repair["records"]] == ["", PROGRESS_NOTE, COMPLETION_NOTE]
                    requester_page.screenshot(path=str(output_dir / "04-requester-after-restart.png"), full_page=True)
                    (output_dir / "verification.json").write_text(json.dumps({
                        "资产编号": ASSET_ID,
                        "应用已重启": True,
                        "借出与预约保持一致": final_state == original,
                        "报修记录": repair,
                        "报修前设备信息": original,
                        "重启后设备信息": final_state,
                    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            finally:
                browser.close()
    print("设备报修冒烟验证通过，使用者提交、管理员处理、重启回看及原借出预约信息均已核验。")
    print(f"浏览器截图与验证结果已保存至 {output_dir}。")


def main() -> int:
    parser = ChineseArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="显示帮助并退出")
    parser.add_argument("--output-dir", type=Path, metavar="目录", default=ROOT / "artifacts/repair-requests", help="浏览器截图与验证结果目录")
    args = parser.parse_args()
    try:
        run(args.output_dir.resolve())
    except ImportError:
        print("缺少浏览器依赖，请运行 python -m pip install playwright 及 python -m playwright install chromium。", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"设备报修冒烟验证失败，{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
