from __future__ import annotations

import json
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


def test_preview_and_pdf_use_catalog_identifier_and_name_without_private_fields(tmp_path, monkeypatch):
    monkeypatch.setenv("SPATIAL_HUB_SESSION_SECRET", "asset-label-tests-only-secret-key-32-bytes")
    monkeypatch.setenv(
        "SPATIAL_HUB_AUTH_USERS_JSON",
        json.dumps({
            "demo-admin": {"password": "demo-pass", "role": "admin"},
            "demo-requester": {"password": "demo-pass", "role": "requester"},
        }),
    )
    monkeypatch.setenv("SPATIAL_HUB_COOKIE_SECURE", "false")
    app = create_app(db_path=tmp_path / "labels.db", seed=True)
    with TestClient(app) as client:
        anonymous_detail = client.get("/assets/EQ-A105-001", follow_redirects=False)
        assert anonymous_detail.status_code == 303
        assert anonymous_detail.headers["location"].startswith("/auth/login?next=")
        denied = client.post(
            "/api/asset-labels/preview",
            json={"asset_ids": ["EQ-A105-001"], "base_url": "https://hub.example"},
        )
        assert denied.status_code == 401
        login = client.post(
            "/auth/login",
            data={"username": "demo-admin", "password": "demo-pass", "next": "/"},
            follow_redirects=False,
        )
        assert login.status_code == 303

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
            assert set(label) == {"asset_id", "name", "asset_url", "qr_svg"}
            assert not {"serial_number", "borrower", "phone", "email"}.intersection(label)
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

    with TestClient(app) as requester_client:
        login = requester_client.post(
            "/auth/login",
            data={"username": "demo-requester", "password": "demo-pass", "next": "/"},
            follow_redirects=False,
        )
        assert login.status_code == 303
        forbidden = requester_client.post(
            "/api/asset-labels/pdf",
            json={"asset_ids": ["EQ-A105-001"], "base_url": "https://hub.example"},
        )
        assert forbidden.status_code == 403
