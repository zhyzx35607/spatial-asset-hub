from __future__ import annotations

from app.main import create_app


def test_asset_tags_are_saved_normalized_and_returned_in_asset_api(client):
    asset_id = "EQ-A102-001"

    saved = client.patch(
        f"/api/assets/{asset_id}/tags",
        json={"tags": ["  calibration  ", "", "fragile", "calibration", "  "]},
    )
    assert saved.status_code == 200
    assert saved.json() == {"tags": ["calibration", "fragile"]}

    detail = client.get(f"/api/assets/{asset_id}")
    assert detail.status_code == 200
    assert detail.json()["tags"] == ["calibration", "fragile"]
    assert "calibration" in client.get(f"/assets/{asset_id}").text

    cleared = client.patch(f"/api/assets/{asset_id}/tags", json={"tags": []})
    assert cleared.status_code == 200
    assert cleared.json() == {"tags": []}
    assert client.get(f"/api/assets/{asset_id}").json()["tags"] == []


def test_asset_tags_survive_application_restart(tmp_path, authenticated_client_factory):
    db_path = tmp_path / "asset-tags.db"
    asset_id = "EQ-A102-001"
    tags = ["calibration", "fragile"]

    with authenticated_client_factory(create_app(db_path=db_path, seed=True)) as client:
        saved = client.patch(f"/api/assets/{asset_id}/tags", json={"tags": tags})
        assert saved.status_code == 200
        assert saved.json() == {"tags": tags}

    restarted_app = create_app(db_path=db_path, seed=False)
    with authenticated_client_factory(restarted_app) as restarted:
        restored = restarted.get(f"/api/assets/{asset_id}")

    assert restored.status_code == 200
    assert restored.json()["tags"] == tags


def test_asset_tags_patch_rejects_unknown_assets_and_invalid_limits(client):
    missing = client.patch("/api/assets/does-not-exist/tags", json={"tags": ["lost"]})
    assert missing.status_code == 404

    too_long = client.patch(
        "/api/assets/EQ-A102-001/tags",
        json={"tags": ["x" * 101]},
    )
    assert too_long.status_code == 422

    too_many = client.patch(
        "/api/assets/EQ-A102-001/tags",
        json={"tags": [str(index) for index in range(101)]},
    )
    assert too_many.status_code == 422


def test_requesters_cannot_update_asset_tags(tmp_path, authenticated_client_factory):
    app = create_app(db_path=tmp_path / "requester_tags.db", seed=True)
    with authenticated_client_factory(
        app,
        username="requester.test",
        password="synthetic-requester-pass",
    ) as requester:
        denied = requester.patch(
            "/api/assets/EQ-A102-001/tags",
            json={"tags": ["restricted"]},
        )

    assert denied.status_code == 403
