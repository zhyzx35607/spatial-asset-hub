from __future__ import annotations

import sqlite3

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app.main import create_app
from spatial_asset_hub.asset_labels.api import LabelRequest, _asset_url, _layout


def test_asset_url_uses_existing_equipment_detail_route_and_encodes_id():
    assert _asset_url("https://hub.example/tenant/?old=1#view", "EQ/A 01") == (
        "https://hub.example/tenant/assets/EQ%2FA%2001"
    )
    try:
        _asset_url("javascript:alert(1)", "EQ-1")
    except HTTPException as error:
        assert error.status_code == 422
    else:
        raise AssertionError("Non-http application URLs must be rejected")


def test_layouts_report_physical_label_sheet_geometry():
    a4 = _layout(LabelRequest(asset_ids=["EQ-1"], base_url="https://hub.example", paper_size="a4"))
    letter = _layout(LabelRequest(asset_ids=["EQ-1"], base_url="https://hub.example", paper_size="letter"))
    small = _layout(LabelRequest(asset_ids=["EQ-1"], base_url="https://hub.example", layout="small"))

    assert (a4["columns"], a4["rows"], a4["labels_per_page"]) == (3, 9, 27)
    assert (letter["columns"], letter["rows"], letter["labels_per_page"]) == (3, 10, 30)
    assert (small["page_width_mm"], small["page_height_mm"], small["labels_per_page"]) == (50, 30, 1)


def test_preview_and_pdf_use_catalog_identifier_name_and_serial(tmp_path):
    app = create_app(db_path=tmp_path / "labels.db", seed=True)
    with TestClient(app) as client:
        assets = client.get("/api/assets").json()
        selected = assets[:2]
        assert len(selected) == 2
        response = client.post(
            "/api/asset-labels/preview",
            json={
                "asset_ids": [asset["asset_id"] for asset in selected],
                "base_url": "https://hub.example/app/",
                "layout": "sheet",
                "paper_size": "letter",
                "start_position": 2,
            },
        )
        assert response.status_code == 200
        preview = response.json()
        assert preview["start_position"] == 2
        assert preview["pages"] == 1
        assert [label["asset_id"] for label in preview["labels"]] == [asset["asset_id"] for asset in selected]
        for label, asset in zip(preview["labels"], selected, strict=True):
            assert label["name"] == asset["name"]
            assert label["serial_number"] == asset["serial_number"]
            assert label["asset_url"] == f"https://hub.example/app/assets/{asset['asset_id']}"
            assert label["qr_svg"].startswith("<?xml") or "<svg" in label["qr_svg"]

        pdf = client.post(
            "/api/asset-labels/pdf",
            json={"asset_ids": [asset["asset_id"] for asset in selected], "base_url": "https://hub.example/app"},
        )
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF-")
        detail = client.get(f"/assets/{selected[0]['asset_id']}")
        assert detail.status_code == 200
        assert 'lang="zh-CN"' in detail.text
        assert "打印二维码标签" in detail.text
        assert f"print_asset={selected[0]['asset_id']}" in detail.text

        with sqlite3.connect(app.state.db_path) as conn:
            conn.execute(
                "INSERT INTO room_assets (asset_id, name, asset_type) VALUES (?, ?, ?)",
                ("EQ/TEST 01", "Test device", "Sensor"),
            )
        encoded_id = "EQ%2FTEST%2001"
        assert client.get(f"/api/assets/{encoded_id}").json()["asset_id"] == "EQ/TEST 01"
        assert "<h1>Test device</h1>" in client.get(f"/assets/{encoded_id}").text
