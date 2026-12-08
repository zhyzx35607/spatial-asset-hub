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

    pdf = client.post("/api/asset-labels/pdf", json=payload)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
