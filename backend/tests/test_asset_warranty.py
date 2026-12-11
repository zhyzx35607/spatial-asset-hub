import csv
import io
import sqlite3
from datetime import UTC, date, datetime, timedelta

import pytest


def test_asset_warranty_create_edit_details_and_status_filters(client):
    today = datetime.now(UTC).date()
    start = (today - timedelta(days=90)).isoformat()
    assets = {
        "WARRANTY-NONE": {"asset_id": "WARRANTY-NONE", "name": "保修未登记设备", "asset_type": "检测设备"},
        "WARRANTY-UPCOMING": {
            "asset_id": "WARRANTY-UPCOMING",
            "name": "即将到期设备",
            "asset_type": "检测设备",
            "warranty_vendor": "示例厂商",
            "warranty_start_date": start,
            "warranty_expiry_date": (today + timedelta(days=1)).isoformat(),
        },
        "WARRANTY-EXPIRED": {
            "asset_id": "WARRANTY-EXPIRED",
            "name": "已过期设备",
            "asset_type": "检测设备",
            "warranty_start_date": (today - timedelta(days=365)).isoformat(),
            "warranty_expiry_date": (today - timedelta(days=1)).isoformat(),
        },
    }
    for asset in assets.values():
        assert client.post("/api/assets", json=asset).status_code == 201

    detail = client.get("/api/assets/WARRANTY-UPCOMING").json()
    assert detail["warranty_vendor"] == "示例厂商"
    assert detail["warranty_status"] == "upcoming"
    page = client.get("/assets/WARRANTY-UPCOMING")
    assert page.status_code == 200
    assert "示例厂商" in page.text and "即将到期" in page.text

    def filtered_ids(status: str) -> set[str]:
        return {
            asset["asset_id"]
            for asset in client.get("/api/assets", params={"warranty_status": status}).json()
        }

    assert "WARRANTY-NONE" in filtered_ids("none")
    assert "WARRANTY-UPCOMING" in filtered_ids("upcoming")
    assert "WARRANTY-EXPIRED" in filtered_ids("expired")

    edited = client.patch(
        "/api/assets/WARRANTY-UPCOMING",
        json={"warranty_expiry_date": (today + timedelta(days=60)).isoformat()},
    )
    assert edited.status_code == 200
    assert edited.json()["warranty_status"] == "active"
    assert "WARRANTY-UPCOMING" in filtered_ids("active")

    invalid_period = client.post(
        "/api/assets",
        json={
            "asset_id": "WARRANTY-INVALID",
            "name": "日期错误设备",
            "asset_type": "检测设备",
            "warranty_start_date": (today + timedelta(days=2)).isoformat(),
            "warranty_expiry_date": today.isoformat(),
        },
    )
    assert invalid_period.status_code == 422


def test_asset_depreciation_details_report_filters_and_csv(client):
    today = date.today()
    purchase_date = date(today.year - 1, 1, 1)
    original_value = 1200.0
    useful_life_years = 10
    room = client.get("/api/rooms").json()[0]
    room_id = room["id"]
    asset = {
        "asset_id": "DEPRECIATION-E2E",
        "name": "折旧汇总验证设备",
        "asset_type": "检测设备",
        "assigned_room_id": room_id,
        "purchase_date": purchase_date.isoformat(),
        "asset_original_value": original_value,
        "useful_life_years": useful_life_years,
    }

    created = client.post("/api/assets", json=asset)
    assert created.status_code == 201
    elapsed_months = min(12 + today.month, useful_life_years * 12)
    expected_accumulated = round(original_value * elapsed_months / (useful_life_years * 12), 2)
    assert created.json()["accumulated_depreciation"] == pytest.approx(expected_accumulated)
    assert created.json()["current_value"] == pytest.approx(original_value - expected_accumulated)

    small_asset = {
        "asset_id": "DEPRECIATION-SMALL",
        "name": "低值折旧验证设备",
        "asset_type": "低值验证",
        "assigned_room_id": room_id,
        "purchase_date": purchase_date.isoformat(),
        "asset_original_value": 1.005,
        "useful_life_years": 1,
    }
    small_created = client.post("/api/assets", json=small_asset)
    assert small_created.status_code == 201
    assert small_created.json()["asset_original_value"] == 1.01

    rounded_to_zero = client.post(
        "/api/assets",
        json={
            "asset_id": "DEPRECIATION-ROUNDED-ZERO",
            "name": "分币量化验证设备",
            "asset_type": "低值验证",
            "assigned_room_id": room_id,
            "purchase_date": purchase_date.isoformat(),
            "asset_original_value": 0.004,
            "useful_life_years": 1,
        },
    )
    assert rounded_to_zero.status_code == 422

    legacy_rounded_to_zero = {
        "asset_id": "DEPRECIATION-LEGACY-ZERO",
        "name": "历史低值设备",
        "asset_type": "低值验证",
        "assigned_room_id": room_id,
        "purchase_date": purchase_date.isoformat(),
        "asset_original_value": 0.01,
        "useful_life_years": 1,
    }
    assert client.post("/api/assets", json=legacy_rounded_to_zero).status_code == 201

    # Simulate a legacy row whose stored original value has more than two decimals.
    with sqlite3.connect(client.app.state.db_path) as conn:
        conn.execute(
            "UPDATE room_assets SET asset_original_value = ? WHERE asset_id = ?",
            (1.005, small_asset["asset_id"]),
        )
        conn.execute(
            "UPDATE room_assets SET asset_original_value = ? WHERE asset_id = ?",
            (0.004, legacy_rounded_to_zero["asset_id"]),
        )
    small_detail = client.get(f"/api/assets/{small_asset['asset_id']}").json()
    assert small_detail["asset_original_value"] == 1.01
    assert small_detail["accumulated_depreciation"] == 1.01
    assert small_detail["current_value"] == 0.0
    small_filters = {"asset_type": "低值验证", "year": today.year}
    small_report = client.get("/api/reports/asset-depreciation.json", params=small_filters).json()
    assert small_report["items"] == [
        {
            "year": today.year,
            "room_id": room_id,
            "room_code": room["room_code"],
            "room_name": room["room_name"],
            "asset_type": "低值验证",
            "asset_count": 2,
            "original_value": 1.01,
            "annual_depreciation": 0.0,
            "accumulated_depreciation": 1.01,
            "net_book_value": 0.0,
        }
    ]
    small_export = client.get(
        "/api/reports/asset-depreciation.csv", params=small_filters
    )
    small_csv_row = next(csv.DictReader(io.StringIO(small_export.text)))
    assert small_csv_row["资产原值"] == "1.01"
    assert small_csv_row["累计折旧"] == "1.01"
    assert small_csv_row["年末净值"] == "0.00"

    filters = {"room_id": room_id, "asset_type": "检测设备", "year": today.year}
    report = client.get("/api/reports/asset-depreciation.json", params=filters)
    assert report.status_code == 200
    assert report.json()["items"] == [
        {
            "year": today.year,
            "room_id": room_id,
            "room_code": room["room_code"],
            "room_name": room["room_name"],
            "asset_type": "检测设备",
            "asset_count": 1,
            "original_value": original_value,
            "annual_depreciation": original_value / useful_life_years,
            "accumulated_depreciation": original_value * elapsed_months / (useful_life_years * 12),
            "net_book_value": original_value * (useful_life_years * 12 - elapsed_months)
            / (useful_life_years * 12),
        }
    ]

    exported = client.get("/api/reports/asset-depreciation.csv", params=filters)
    assert exported.status_code == 200
    csv_row = next(csv.DictReader(io.StringIO(exported.text)))
    assert csv_row["资产类别"] == "检测设备"
    assert csv_row["资产数量"] == "1"
    assert float(csv_row["当年折旧"]) == pytest.approx(original_value / useful_life_years)
    assert float(csv_row["累计折旧"]) == pytest.approx(
        original_value * elapsed_months / (useful_life_years * 12)
    )
    assert float(csv_row["年末净值"]) == pytest.approx(
        original_value * (useful_life_years * 12 - elapsed_months) / (useful_life_years * 12)
    )
