#!/usr/bin/env python3
"""通过已启动的真实 HTTP 服务验证维护计划、筛选、完成与 CSV 导出。

脚本使用预置资产 EQ-STK-101-005，并在服务数据库中留下可识别的烟测计划。
通过 BASE_URL、SPATIAL_HUB_SMOKE_USERNAME 和 SPATIAL_HUB_SMOKE_PASSWORD
可配置服务地址及登录账号；测试账号和密码必须显式通过环境变量提供。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import secrets
import sys
from datetime import date, timedelta
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

ASSET_ID = "EQ-STK-101-005"
EXPECTED_ROOM_CODE = "STK-101"
EXPECTED_ASSET_TYPE = "投影仪"


class ApiClient:
    """基于标准库 urllib 的带 Cookie HTTP 客户端。"""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, object] | None = None,
        form: dict[str, str] | None = None,
    ) -> tuple[int, str, str]:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif form is not None:
            data = urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                return (
                    response.status,
                    response.read().decode("utf-8"),
                    response.headers.get("Content-Type", ""),
                )
        except HTTPError as response:
            return (
                response.code,
                response.read().decode("utf-8"),
                response.headers.get("Content-Type", ""),
            )

    def json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, object] | None = None,
        expected_status: int = 200,
    ) -> object:
        status, body, _ = self.request(method, path, payload=payload)
        require(
            status == expected_status,
            f"{method} {path} 应返回 HTTP {expected_status}，实际为 HTTP {status}：{body[:500]}",
        )
        try:
            return json.loads(body)
        except json.JSONDecodeError as error:
            raise AssertionError(
                f"{method} {path} 返回非 JSON 响应：{body[:300]}"
            ) from error

    def login(self) -> None:
        username = os.environ.get("SPATIAL_HUB_SMOKE_USERNAME")
        password = os.environ.get("SPATIAL_HUB_SMOKE_PASSWORD")
        require(
            bool(username and password),
            "请通过 SPATIAL_HUB_SMOKE_USERNAME 和 SPATIAL_HUB_SMOKE_PASSWORD 配置烟测账号。",
        )
        status, body, _ = self.request(
            "POST",
            "/auth/login",
            form={"username": username, "password": password, "next": "/"},
        )
        require(status not in (401, 403), "维护日历烟测登录失败：请核对账号和密码。")
        current_user = self.json("GET", "/auth/me")
        require(
            isinstance(current_user, dict)
            and current_user.get("username") == username,
            f"登录 Cookie 未生效：{body[:300]}",
        )


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def query_path(path: str, params: dict[str, object]) -> str:
    return f"{path}?{urlencode(params)}"


def schedules_for_filter(
    client: ApiClient, *, room_id: int, asset_type: str, due_status: str
) -> list[dict[str, object]]:
    path = query_path(
        "/api/maintenance-calendar",
        {
            "room_id": room_id,
            "asset_type": asset_type,
            "due_status": due_status,
            "status": "scheduled",
        },
    )
    schedules = client.json("GET", path)
    require(isinstance(schedules, list), "维护计划筛选接口没有返回数组。")
    return schedules


def check_schedule_fields(
    schedule: dict[str, object],
    *,
    expected_due: str,
    expected_interval: int,
    expected_note: str,
    expected_due_status: str,
) -> None:
    expected_values = {
        "asset_id": ASSET_ID,
        "asset_type": EXPECTED_ASSET_TYPE,
        "interval_days": expected_interval,
        "maintenance_note": expected_note,
        "due_date": expected_due,
        "due_status": expected_due_status,
    }
    for field, expected in expected_values.items():
        require(
            schedule.get(field) == expected,
            f"计划字段 {field} 应为 {expected!r}，实际为 {schedule.get(field)!r}。",
        )
    require("last_maintained_on" in schedule, "计划响应缺少 last_maintained_on 字段。")
    require(schedule.get("status") == "scheduled", "新建计划状态应为 scheduled。")


def run(base_url: str) -> dict[str, object]:
    base_url = base_url.rstrip("/")
    client = ApiClient(base_url)
    client.login()

    asset_path = f"/api/maintenance-calendar/assets/{quote(ASSET_ID, safe='')}"
    asset_schedules = client.json("GET", asset_path)
    require(
        isinstance(asset_schedules, dict)
        and isinstance(asset_schedules.get("asset"), dict),
        "维护日历设备详情格式不正确。",
    )
    asset = asset_schedules["asset"]
    require(asset.get("asset_id") == ASSET_ID, f"种子数据中未找到设备 {ASSET_ID}。")
    require(
        asset.get("room_code") == EXPECTED_ROOM_CODE,
        f"设备 {ASSET_ID} 应位于 {EXPECTED_ROOM_CODE}，实际为 {asset.get('room_code')!r}。",
    )
    require(
        asset.get("asset_type") == EXPECTED_ASSET_TYPE,
        f"设备 {ASSET_ID} 类别应为 {EXPECTED_ASSET_TYPE}，实际为 {asset.get('asset_type')!r}。",
    )
    room_id = asset.get("room_id")
    require(isinstance(room_id, int), f"设备 {ASSET_ID} 未关联有效空间 ID。")

    today = date.today()
    overdue_date = (today - timedelta(days=1)).isoformat()
    upcoming_date = (today + timedelta(days=30)).isoformat()
    run_marker = f"maintenance-calendar-smoke-{secrets.token_hex(5)}"
    overdue_note = f"{run_marker}-overdue"
    upcoming_note = f"{run_marker}-upcoming"
    completion_note = f"{run_marker}-completion"
    overdue_interval = 17
    upcoming_interval = 41

    def create_plan(due_date: str, interval_days: int, note: str) -> dict[str, object]:
        created = client.json(
            "POST",
            "/api/maintenance-calendar",
            payload={
                "asset_id": ASSET_ID,
                "interval_days": interval_days,
                "last_maintained_on": (today - timedelta(days=60)).isoformat(),
                "maintenance_note": note,
                "due_date": due_date,
            },
            expected_status=201,
        )
        require(isinstance(created, dict), "创建维护计划没有返回计划对象。")
        return created

    overdue_plan = create_plan(overdue_date, overdue_interval, overdue_note)
    upcoming_plan = create_plan(upcoming_date, upcoming_interval, upcoming_note)
    overdue_id = overdue_plan.get("id")
    upcoming_id = upcoming_plan.get("id")
    require(isinstance(overdue_id, int), "逾期维护计划响应缺少有效 id。")
    require(isinstance(upcoming_id, int), "未来维护计划响应缺少有效 id。")

    check_schedule_fields(
        overdue_plan,
        expected_due=overdue_date,
        expected_interval=overdue_interval,
        expected_note=overdue_note,
        expected_due_status="overdue",
    )
    check_schedule_fields(
        upcoming_plan,
        expected_due=upcoming_date,
        expected_interval=upcoming_interval,
        expected_note=upcoming_note,
        expected_due_status="upcoming",
    )

    overdue_matches = schedules_for_filter(
        client,
        room_id=room_id,
        asset_type=EXPECTED_ASSET_TYPE,
        due_status="overdue",
    )
    require(
        any(item.get("id") == overdue_id for item in overdue_matches),
        "room_id、asset_type、due_status=overdue 筛选没有返回刚创建的逾期计划。",
    )
    require(
        all(
            item.get("room_id") == room_id
            and item.get("asset_type") == EXPECTED_ASSET_TYPE
            and item.get("due_status") == "overdue"
            for item in overdue_matches
        ),
        "逾期筛选结果不符合 room_id、asset_type 或 due_status 条件。",
    )

    upcoming_matches = schedules_for_filter(
        client,
        room_id=room_id,
        asset_type=EXPECTED_ASSET_TYPE,
        due_status="upcoming",
    )
    require(
        any(item.get("id") == upcoming_id for item in upcoming_matches),
        "room_id、asset_type、due_status=upcoming 筛选没有返回刚创建的未来计划。",
    )
    require(
        all(
            item.get("room_id") == room_id
            and item.get("asset_type") == EXPECTED_ASSET_TYPE
            and item.get("due_status") == "upcoming"
            for item in upcoming_matches
        ),
        "未来筛选结果不符合 room_id、asset_type 或 due_status 条件。",
    )

    completed = client.json(
        "POST",
        f"/api/maintenance-calendar/{overdue_id}/complete",
        payload={"completion_note": completion_note},
    )
    require(isinstance(completed, dict), "完成维护计划没有返回计划对象。")
    require(completed.get("status") == "completed", "计划完成后状态不是 completed。")
    require(
        completed.get("completion_note") == completion_note,
        "完成响应没有保存 completion_note。",
    )
    completion_date_text = completed.get("last_maintained_on")
    require(isinstance(completion_date_text, str), "完成计划缺少 last_maintained_on 日期。")
    completion_date = date.fromisoformat(completion_date_text)
    expected_next_date = (completion_date + timedelta(days=overdue_interval)).isoformat()
    next_schedule = completed.get("next_schedule")
    require(isinstance(next_schedule, dict), "完成计划没有自动生成 next_schedule。")
    require(
        next_schedule.get("due_date") == expected_next_date,
        "自动生成的下次维护日期不等于完成日期加 interval_days。",
    )

    history = client.json("GET", asset_path)
    require(isinstance(history, dict), "读取维护历史时响应格式不正确。")
    history_schedules = history.get("schedules")
    require(isinstance(history_schedules, list), "设备维护历史缺少 schedules 数组。")
    completed_history = next(
        (item for item in history_schedules if item.get("id") == overdue_id), None
    )
    require(isinstance(completed_history, dict), "设备维护历史中找不到已完成计划。")
    require(completed_history.get("status") == "completed", "历史未保留 completed 状态。")
    require(
        completed_history.get("completion_note") == completion_note,
        "维护历史没有保留 completion_note。",
    )
    next_id = next_schedule.get("id")
    next_history = next(
        (item for item in history_schedules if item.get("id") == next_id), None
    )
    require(isinstance(next_history, dict), "设备维护历史中找不到自动生成的下次计划。")
    require(
        next_history.get("due_date") == expected_next_date
        and next_history.get("interval_days") == overdue_interval,
        "维护历史中的下次计划日期或 interval_days 不正确。",
    )

    export_path = query_path(
        "/api/maintenance-calendar/export.csv",
        {
            "room_id": room_id,
            "asset_type": EXPECTED_ASSET_TYPE,
            "due_status": "upcoming",
            "status": "scheduled",
        },
    )
    status, csv_body, content_type = client.request("GET", export_path)
    require(status == 200, f"维护计划 CSV 导出返回 HTTP {status}：{csv_body[:300]}")
    require("text/csv" in content_type.lower(), f"CSV 导出 Content-Type 不正确：{content_type}")
    rows = list(csv.DictReader(io.StringIO(csv_body.lstrip("\ufeff"))))
    require(
        any(
            ASSET_ID in row.values() and upcoming_note in row.values()
            for row in rows
        ),
        "筛选后的 CSV 未包含目标资产及对应的未来计划备注。",
    )

    return {
        "asset_id": ASSET_ID,
        "room_code": EXPECTED_ROOM_CODE,
        "asset_type": EXPECTED_ASSET_TYPE,
        "run_marker": run_marker,
        "overdue_schedule_id": overdue_id,
        "overdue_due_date": overdue_date,
        "upcoming_schedule_id": upcoming_id,
        "upcoming_due_date": upcoming_date,
        "next_schedule_id": next_id,
        "next_due_date": expected_next_date,
        "csv_rows": len(rows),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="通过真实 HTTP 服务验证保养计划创建、筛选、完成和 CSV 导出。"
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("BASE_URL", "http://127.0.0.1:8000"),
        help="服务根地址（默认读取 BASE_URL，未设置时使用 http://127.0.0.1:8000）",
    )
    return parser.parse_args()


def main() -> int:
    try:
        result = run(parse_args().base_url)
    except Exception as error:
        print(f"维护日历 HTTP 冒烟验证失败：{error}", file=sys.stderr)
        return 1
    print(
        "维护日历 HTTP 冒烟验证通过：登录、已有资产、逾期/未来筛选、"
        "维护完成与历史、周期续排及 CSV 导出均已核验。"
    )
    print(
        f"资产：{result['asset_id']} "
        f"（{result['room_code']}，{result['asset_type']}）。"
    )
    print(f"烟测标识：{result['run_marker']}。")
    print(
        f"计划：逾期 #{result['overdue_schedule_id']} "
        f"({result['overdue_due_date']})；未来 #{result['upcoming_schedule_id']} "
        f"({result['upcoming_due_date']})；续排 #{result['next_schedule_id']} "
        f"({result['next_due_date']})；筛选导出 {result['csv_rows']} 行。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
