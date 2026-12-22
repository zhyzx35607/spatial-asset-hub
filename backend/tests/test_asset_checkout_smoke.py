"""资产借还主流程的精简端到端冒烟验证。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta

from app.main import create_app


def test_equipment_checkout_asset_filters_by_model_format_and_preview_status(client):
    assets = (
        ("MODEL-FILTER-OBJ-AVAILABLE", "OBJ preview", "Model"),
        ("MODEL-FILTER-OBJ-UNSUPPORTED", "OBJ unsupported", "Model"),
        ("MODEL-FILTER-STL-AVAILABLE", "STL preview", "Model"),
        ("MODEL-FILTER-PLY-UNSUPPORTED", "PLY unsupported", "Model"),
        ("MODEL-FILTER-NO-MODEL", "No model", "Model"),
        ("MODEL-FILTER-UNKNOWN-FORMAT", "Unknown format", "Model"),
        ("MODEL-FILTER-HIDDEN-FORMAT", "Hidden format", "Model"),
        ("MODEL-FILTER-TRAILING-FORMAT", "Trailing format", "Model"),
    )
    models = (
        ("MODEL-FILTER-OBJ-AVAILABLE", "tool.v2.OBJ", 320, None),
        ("MODEL-FILTER-OBJ-UNSUPPORTED", "empty.obj", None, b"preview bytes"),
        ("MODEL-FILTER-STL-AVAILABLE", "tool.stl", 80, b""),
        ("MODEL-FILTER-PLY-UNSUPPORTED", "points.ply", 0, b"preview bytes"),
        ("MODEL-FILTER-UNKNOWN-FORMAT", "README", None, None),
        ("MODEL-FILTER-HIDDEN-FORMAT", ".hidden", None, None),
        ("MODEL-FILTER-TRAILING-FORMAT", "model.", None, None),
    )
    with sqlite3.connect(client.app.state.db_path) as conn:
        conn.executemany(
            "INSERT INTO room_assets (asset_id, name, asset_type) VALUES (?, ?, ?)",
            assets,
        )
        conn.executemany(
            """INSERT INTO asset_models
               (asset_id, filename, triangle_count, preview_png, original)
               VALUES (?, ?, ?, ?, ?)""",
            [(*model, b"original model bytes") for model in models],
        )

    by_format = client.get(
        "/api/equipment-checkout/assets", params={"file_format": "obj"}
    )
    assert by_format.status_code == 200
    assert [item["asset_id"] for item in by_format.json()] == [
        "MODEL-FILTER-OBJ-AVAILABLE",
        "MODEL-FILTER-OBJ-UNSUPPORTED",
    ]
    dotted_format = client.get(
        "/api/equipment-checkout/assets", params={"file_format": ".OBJ"}
    )
    assert [item["asset_id"] for item in dotted_format.json()] == [
        "MODEL-FILTER-OBJ-AVAILABLE",
        "MODEL-FILTER-OBJ-UNSUPPORTED",
    ]
    unknown_format = client.get(
        "/api/equipment-checkout/assets",
        params={"q": "MODEL-FILTER", "file_format": "未知格式"},
    )
    assert unknown_format.status_code == 200
    assert [item["asset_id"] for item in unknown_format.json()] == [
        "MODEL-FILTER-HIDDEN-FORMAT",
        "MODEL-FILTER-TRAILING-FORMAT",
        "MODEL-FILTER-UNKNOWN-FORMAT",
    ]

    available = client.get(
        "/api/equipment-checkout/assets", params={"preview_status": "available"}
    )
    assert available.status_code == 200
    assert [item["asset_id"] for item in available.json()] == [
        "MODEL-FILTER-OBJ-AVAILABLE",
        "MODEL-FILTER-STL-AVAILABLE",
    ]
    available_previews = {item["asset_id"]: item["model_preview"] for item in available.json()}
    assert all(preview["preview_url"] for preview in available_previews.values())

    missing = client.get(
        "/api/equipment-checkout/assets",
        params={"q": "MODEL-FILTER", "preview_status": "missing"},
    )
    assert missing.status_code == 200
    assert [item["asset_id"] for item in missing.json()] == [
        "MODEL-FILTER-HIDDEN-FORMAT",
        "MODEL-FILTER-NO-MODEL",
        "MODEL-FILTER-OBJ-UNSUPPORTED",
        "MODEL-FILTER-PLY-UNSUPPORTED",
        "MODEL-FILTER-TRAILING-FORMAT",
        "MODEL-FILTER-UNKNOWN-FORMAT",
    ]
    missing_previews = {item["asset_id"]: item["model_preview"] for item in missing.json()}
    assert missing_previews["MODEL-FILTER-NO-MODEL"] is None
    assert all(
        preview["preview_url"] is None
        for asset_id, preview in missing_previews.items()
        if preview is not None
    )

    for invalid_status in ("unsupported", "pending"):
        response = client.get(
            "/api/equipment-checkout/assets", params={"preview_status": invalid_status}
        )
        assert response.status_code == 422
    excessive_format = client.get(
        "/api/equipment-checkout/assets", params={"file_format": "x" * 101}
    )
    assert excessive_format.status_code == 422


def test_asset_checkout_smoke_and_restart(client, authenticated_client_factory):
    """真实创建资产，借出、延期为逾期、归还并重启后仍保留历史。"""

    room = client.get("/api/rooms").json()[0]
    room_snapshot = {
        "id": room["id"],
        "room_code": room["room_code"],
        "room_name": room["room_name"],
    }
    asset_id = "CHECKOUT-SMOKE-001"
    created = client.post(
        "/api/assets",
        json={
            "asset_id": asset_id,
            "name": "借还冒烟验证相机",
            "asset_type": "相机",
            "serial_number": "SMOKE-001",
            "assigned_room_id": room["id"],
        },
    )
    assert created.status_code == 201

    due_date = (date.today() + timedelta(days=30)).isoformat()
    checked_out = client.post(
        f"/api/equipment-checkout/assets/{asset_id}/checkout",
        json={
            "borrower": "冒烟测试用户",
            "contact_note": "办公室分机：未登记",
            "due_date": due_date,
            "handoff_note": "相机、电池和收纳包",
        },
    )
    assert checked_out.status_code == 201
    loan = checked_out.json()
    loan_id = loan.get("loan_id", loan["id"])
    assert loan["borrower"] == "冒烟测试用户"
    assert loan["due_date"] == due_date
    assert loan["contact_note"] == "办公室分机：未登记"

    checked_out_assets = client.get(
        "/api/equipment-checkout/assets", params={"availability": "checked_out"}
    )
    assert checked_out_assets.status_code == 200
    listed = next(item for item in checked_out_assets.json() if item["asset_id"] == asset_id)
    assert listed["availability"] == "checked_out"
    assert listed["current_holder"] == "冒烟测试用户"
    assert listed["checkout_due_date"] == due_date

    overdue_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    extended = client.patch(
        f"/api/equipment-checkout/loans/{loan_id}",
        json={"due_date": overdue_date, "change_note": "借用人要求延期后补录逾期日期"},
    )
    assert extended.status_code == 200
    assert extended.json()["due_date"] == overdue_date

    overdue_assets = client.get(
        "/api/equipment-checkout/assets", params={"availability": "overdue"}
    )
    assert overdue_assets.status_code == 200
    overdue = next(item for item in overdue_assets.json() if item["asset_id"] == asset_id)
    assert overdue["current_holder"] == "冒烟测试用户"
    assert overdue["due_status"] == "overdue"

    returned = client.post(
        f"/api/equipment-checkout/loans/{loan_id}/return",
        json={"return_note": "设备、电池和收纳包均已归还"},
    )
    assert returned.status_code == 200
    assert returned.json()["returned_at"]

    detail = client.get(f"/api/equipment-checkout/assets/{asset_id}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["asset"]["availability"] == "available"
    assert detail_body["asset"]["assigned_room_id"] == room_snapshot["id"]
    assert detail_body["asset"]["assigned_room_code"] == room_snapshot["room_code"]
    assert detail_body["asset"]["assigned_room_name"] == room_snapshot["room_name"]
    assert detail_body["current_loan"] is None
    assert detail_body["history"][0]["borrower"] == "冒烟测试用户"
    assert detail_body["history"][0]["return_note"] == "设备、电池和收纳包均已归还"

    restarted_app = create_app(db_path=client.app.state.db_path, seed=False)
    with authenticated_client_factory(restarted_app) as restarted:
        restored = restarted.get(f"/api/equipment-checkout/assets/{asset_id}")
        assert restored.status_code == 200
        restored_body = restored.json()
        assert restored_body["asset"]["availability"] == "available"
        assert restored_body["asset"]["assigned_room_code"] == room_snapshot["room_code"]
        assert restored_body["asset"]["assigned_room_name"] == room_snapshot["room_name"]
        assert restored_body["current_loan"] is None
        assert restored_body["history"][0]["borrower"] == "冒烟测试用户"
        assert restored_body["history"][0]["returned_at"]
        assert restored_body["history"][0]["return_note"] == "设备、电池和收纳包均已归还"

