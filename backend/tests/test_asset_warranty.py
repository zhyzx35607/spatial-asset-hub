from datetime import UTC, datetime, timedelta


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
