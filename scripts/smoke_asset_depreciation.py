#!/usr/bin/env python3
"""在隔离 SQLite 中验证设备折旧录入、估值、筛选和 CSV 导出。"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import create_app


PURCHASE_DATE = date(2024, 1, 1)
REPORT_YEAR = 2025
ASSETS = (
    ("EQ-STK-101-001", "工作站", 12000.0, "STK-101"),
    ("EQ-A105-001", "工作站", 24000.0, "A105"),
    ("EQ-STK-101-002", "热成像仪", 6000.0, "STK-101"),
)
USEFUL_LIFE_YEARS = 5
CSV_FIELDS = (
    "年份",
    "空间编号",
    "空间名称",
    "资产类别",
    "资产数量",
    "资产原值",
    "当年折旧",
    "累计折旧",
    "年末净值",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def accumulated_at(original_value: float, cutoff: date) -> float:
    elapsed_months = max(
        0,
        (cutoff.year - PURCHASE_DATE.year) * 12
        + cutoff.month
        - PURCHASE_DATE.month
        + 1,
    )
    depreciated_months = min(elapsed_months, USEFUL_LIFE_YEARS * 12)
    return round(original_value * depreciated_months / (USEFUL_LIFE_YEARS * 12), 2)


def run() -> None:
    environment = {
        "SPATIAL_HUB_SESSION_SECRET": "asset-depreciation-smoke-secret-at-least-32-bytes",
        "SPATIAL_HUB_AUTH_USERS_JSON": json.dumps(
            {"smoke-admin": {"password": "smoke-pass-local-only", "role": "admin"}}
        ),
        "SPATIAL_HUB_COOKIE_SECURE": "false",
    }
    with tempfile.TemporaryDirectory(prefix=".smoke-asset-depreciation-", dir=ROOT) as temp_dir:
        with patch.dict(os.environ, environment):
            app = create_app(db_path=Path(temp_dir) / "assets.db", seed=True)
            with TestClient(app) as client:
                login = client.post(
                    "/auth/login",
                    data={
                        "username": "smoke-admin",
                        "password": "smoke-pass-local-only",
                        "next": "/",
                    },
                    follow_redirects=False,
                )
                require(login.status_code == 303, "演示管理员登录失败。")

                rooms = client.get("/api/rooms")
                require(rooms.status_code == 200, f"读取空间失败：{rooms.text}")
                room_ids = {room["room_code"]: room["id"] for room in rooms.json()}
                require({"STK-101", "A105"} <= room_ids.keys(), "种子数据缺少 STK-101 或 A105 空间。")

                for asset_id, asset_type, original_value, room_code in ASSETS:
                    response = client.patch(
                        f"/api/assets/{quote(asset_id, safe='')}",
                        json={
                            "asset_type": asset_type,
                            "purchase_date": PURCHASE_DATE.isoformat(),
                            "asset_original_value": original_value,
                            "useful_life_years": USEFUL_LIFE_YEARS,
                        },
                    )
                    require(response.status_code == 200, f"录入 {asset_id} 折旧资料失败：{response.text}")
                    require(
                        response.json().get("assigned_room_code") == room_code,
                        f"示例资产 {asset_id} 的空间归属与预期不符。",
                    )

                target_id = ASSETS[0][0]
                detail_response = client.get(f"/api/assets/{quote(target_id, safe='')}")
                require(detail_response.status_code == 200, f"读取资产详情失败：{detail_response.text}")
                detail = detail_response.json()
                original_value = ASSETS[0][2]
                expected_current_depreciation = accumulated_at(original_value, date.today())
                expected_current_value = round(original_value - expected_current_depreciation, 2)
                require(detail.get("purchase_date") == PURCHASE_DATE.isoformat(), "详情未保存购置日期。")
                require(detail.get("asset_original_value") == original_value, "详情未保存资产原值。")
                require(detail.get("useful_life_years") == USEFUL_LIFE_YEARS, "详情未保存使用年限。")
                require(
                    math.isclose(
                        detail.get("accumulated_depreciation", math.nan),
                        expected_current_depreciation,
                        abs_tol=0.01,
                    ),
                    "详情累计折旧与购置日期、原值及使用年限的直线法计算不符。",
                )
                require(
                    math.isclose(detail.get("current_value", math.nan), expected_current_value, abs_tol=0.01),
                    "详情当前估值与直线法计算不符。",
                )

                report_url = "/api/reports/asset-depreciation.json"

                def report(**filters: int | str) -> dict:
                    response = client.get(report_url, params=filters)
                    require(response.status_code == 200, f"读取折旧报告失败：{response.text}")
                    return response.json()

                room_report = report(room_id=room_ids["STK-101"], year=REPORT_YEAR)
                require(
                    {item["asset_type"] for item in room_report["items"]} == {"工作站", "热成像仪"},
                    "按空间筛选未返回该空间内的两个设备类别。",
                )
                category_report = report(asset_type="工作站", year=REPORT_YEAR)
                require(
                    {item["room_code"] for item in category_report["items"]} == {"STK-101", "A105"},
                    "按类别筛选未返回两个空间中的工作站。",
                )
                year_report = report(year=REPORT_YEAR)
                require(
                    len(year_report["items"]) == 3
                    and all(item["year"] == REPORT_YEAR for item in year_report["items"]),
                    "按年度筛选未返回三个演示设备的年度汇总。",
                )

                filters = {
                    "room_id": room_ids["STK-101"],
                    "asset_type": "工作站",
                    "year": REPORT_YEAR,
                }
                selected = report(**filters)
                require(len(selected["items"]) == 1, "空间、类别和年份组合筛选结果应恰含一行。")
                item = selected["items"][0]
                cutoff = date(REPORT_YEAR, 12, 31)
                expected_accumulated = accumulated_at(original_value, cutoff)
                expected_previous_accumulated = accumulated_at(original_value, date(REPORT_YEAR - 1, 12, 31))
                expected_annual = round(expected_accumulated - expected_previous_accumulated, 2)
                expected_net_book_value = round(original_value - expected_accumulated, 2)
                require(item["room_code"] == "STK-101" and item["asset_type"] == "工作站", "筛选汇总维度不符。")
                require(item["asset_count"] == 1, "筛选汇总设备数量不符。")
                require(math.isclose(item["original_value"], original_value, abs_tol=0.01), "年度原值汇总不符。")
                require(math.isclose(item["annual_depreciation"], expected_annual, abs_tol=0.01), "年度折旧汇总不符。")
                require(
                    math.isclose(item["accumulated_depreciation"], expected_accumulated, abs_tol=0.01),
                    "年度累计折旧汇总不符。",
                )
                require(
                    math.isclose(item["net_book_value"], expected_net_book_value, abs_tol=0.01),
                    "年度期末账面价值汇总不符。",
                )
                for key in (
                    "asset_count",
                    "original_value",
                    "annual_depreciation",
                    "accumulated_depreciation",
                    "net_book_value",
                ):
                    require(selected["totals"].get(key) == item[key], f"报告总计 {key} 与明细不符。")

                csv_response = client.get("/api/reports/asset-depreciation.csv", params=filters)
                require(csv_response.status_code == 200, f"导出折旧 CSV 失败：{csv_response.text}")
                csv_rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
                require(len(csv_rows) == 1, f"筛选 CSV 应恰含一行，实际为 {len(csv_rows)} 行。")
                csv_row = csv_rows[0]
                require(set(CSV_FIELDS) <= set(csv_row), f"CSV 缺少汇总列：{csv_row.keys()}。")
                text_fields = {
                    "空间编号": "room_code",
                    "空间名称": "room_name",
                    "资产类别": "asset_type",
                }
                numeric_fields = {
                    "年份": "year",
                    "资产数量": "asset_count",
                    "资产原值": "original_value",
                    "当年折旧": "annual_depreciation",
                    "累计折旧": "accumulated_depreciation",
                    "年末净值": "net_book_value",
                }
                for csv_field, report_field in text_fields.items():
                    require(
                        csv_row[csv_field] == str(item[report_field]),
                        f"CSV 的 {csv_field} 与报告 JSON 不符。",
                    )
                for csv_field, report_field in numeric_fields.items():
                    require(
                        math.isclose(float(csv_row[csv_field]), float(item[report_field]), abs_tol=0.01),
                        f"CSV 的 {csv_field} 与报告 JSON 不符。",
                    )

                print(
                    "设备折旧烟测通过："
                    f"{target_id} 当前估值 {detail['current_value']:.2f} 元，"
                    f"{REPORT_YEAR} 年折旧 {item['annual_depreciation']:.2f} 元，"
                    "空间、类别、年度筛选及 CSV 导出汇总一致。"
                )


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        print(f"设备折旧烟测失败：{error}", file=sys.stderr)
        raise
