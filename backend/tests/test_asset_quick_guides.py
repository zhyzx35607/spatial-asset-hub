"""Functional coverage for asset quick-guide storage and access."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_admin_edits_guide_and_requester_reads_updated_guide(client: TestClient, authenticated_client_factory):
    created = client.post(
        "/api/assets",
        json={"asset_id": "EQ-QG-001", "name": "示例离心机", "asset_type": "离心机"},
    )
    assert created.status_code == 201

    guide_url = "/api/assets/EQ-QG-001/quick-guide"
    initial = {
        "instructions": "开机前确认转子已锁紧。",
        "manuals": [
            {"title": "快速操作手册", "url": "/sample-data/centrifuge-manual.pdf"},
            {"title": "厂商说明书", "url": "https://example.com/manual.pdf"},
        ],
    }
    saved = client.put(guide_url, json=initial)
    assert saved.status_code == 200
    assert saved.json() == {"asset_id": "EQ-QG-001", **initial}

    with authenticated_client_factory(
        client.app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        assert requester.get(guide_url).json() == saved.json()
        assert requester.put(guide_url, json=initial).status_code == 403

    updated = {
        "instructions": "更新后先检查电源，再确认转子锁紧。",
        "manuals": [{"title": "新版快速指南", "url": "/sample-data/centrifuge-v2.pdf"}],
    }
    assert client.put(guide_url, json=updated).json() == {"asset_id": "EQ-QG-001", **updated}

    with authenticated_client_factory(
        client.app, "requester.test", "synthetic-requester-pass"
    ) as requester:
        assert requester.get(guide_url).json() == {"asset_id": "EQ-QG-001", **updated}

    assert client.delete(guide_url).status_code == 204
    assert client.get(guide_url).json() == {"asset_id": "EQ-QG-001", "instructions": "", "manuals": []}


def test_qr_asset_detail_renders_guide_in_order_and_escapes_content(client: TestClient) -> None:
    asset_id = "EQ-QG-002"
    assert client.post(
        "/api/assets", json={"asset_id": asset_id, "name": "说明书展示设备", "asset_type": "仪器"}
    ).status_code == 201
    guide = {
        "instructions": "步骤 & <strong>1</strong>\n保持干燥。",
        "manuals": [
            {"title": "本地 <em>快速手册</em>", "url": "/manuals/quick.pdf?lang=zh&edition=1"},
            {"title": "厂商说明书", "url": "https://example.com/manual.pdf"},
        ],
    }
    assert client.put(f"/api/assets/{asset_id}/quick-guide", json=guide).status_code == 200

    page = client.get(f"/assets/{asset_id}")
    assert page.status_code == 200
    body = page.text
    assert "设备使用说明" in body
    assert "步骤 &amp; &lt;strong&gt;1&lt;/strong&gt;" in body
    assert "&lt;em&gt;快速手册&lt;/em&gt;" in body
    assert 'href="/manuals/quick.pdf?lang=zh&amp;edition=1"' in body
    assert body.index("快速手册") < body.index("厂商说明书")
