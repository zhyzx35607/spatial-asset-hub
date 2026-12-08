"""Functional checks for configurable QR label layouts."""

from fastapi.testclient import TestClient


def test_custom_label_dimensions_drive_preview_and_pdf(client: TestClient) -> None:
    asset_id = client.get("/api/assets").json()[0]["asset_id"]
    payload = {
        "asset_ids": [asset_id],
        "base_url": "http://localhost:5173/",
        "layout": "sheet",
        "paper_size": "a4",
        "start_position": 1,
        "label_width_mm": 40,
        "label_height_mm": 20,
        "show_name": False,
        "show_code": True,
    }

    preview = client.post("/api/asset-labels/preview", json=payload)
    assert preview.status_code == 200
    result = preview.json()
    assert (result["label_width_mm"], result["label_height_mm"]) == (40, 20)
    assert (result["columns"], result["rows"], result["pages"]) == (5, 12, 1)
    assert result["labels"][0]["asset_url"].endswith(f"/assets/{asset_id}")
    assert not {"asset_type", "serial_number"} & result["labels"][0].keys()

    pdf = client.post("/api/asset-labels/pdf", json=payload)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")


def test_label_and_asset_details_keep_login_and_role_permissions(
    tmp_path, authenticated_client_factory
) -> None:
    from app.main import create_app

    app = create_app(db_path=tmp_path / "asset-label-auth.db", seed=True)
    with TestClient(app) as anonymous:
        asset_id = anonymous.get("/api/assets").json()[0]["asset_id"]
        payload = {
            "asset_ids": [asset_id],
            "base_url": "http://localhost:5173",
            "layout": "sheet",
        }

        assert anonymous.get(f"/api/assets/{asset_id}").status_code == 401
        detail = anonymous.get(f"/assets/{asset_id}", follow_redirects=False)
        assert detail.status_code == 303
        assert detail.headers["location"].startswith("/auth/login?")
        assert anonymous.post("/api/asset-labels/preview", json=payload).status_code == 401
        assert anonymous.post("/api/asset-labels/pdf", json=payload).status_code == 401

    with authenticated_client_factory(app, "requester.test", "synthetic-requester-pass") as requester:
        assert requester.post("/api/asset-labels/preview", json=payload).status_code == 403
        assert requester.post("/api/asset-labels/pdf", json=payload).status_code == 403

    with authenticated_client_factory(app) as admin:
        assert admin.post("/api/asset-labels/preview", json=payload).status_code == 200
        assert admin.post("/api/asset-labels/pdf", json=payload).status_code == 200
