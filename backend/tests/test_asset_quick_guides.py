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

    with authenticated_client_factory(client.app, "requester.test") as requester:
        assert requester.get(guide_url).json() == saved.json()
        assert requester.put(guide_url, json=initial).status_code == 403

    updated = {
        "instructions": "更新后先检查电源，再确认转子锁紧。",
        "manuals": [{"title": "新版快速指南", "url": "/sample-data/centrifuge-v2.pdf"}],
    }
    assert client.put(guide_url, json=updated).json() == {"asset_id": "EQ-QG-001", **updated}

    with authenticated_client_factory(client.app, "requester.test") as requester:
        assert requester.get(guide_url).json() == {"asset_id": "EQ-QG-001", **updated}

    assert client.delete(guide_url).status_code == 204
    assert client.get(guide_url).json() == {"asset_id": "EQ-QG-001", "instructions": "", "manuals": []}
