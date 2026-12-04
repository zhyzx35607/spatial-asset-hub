from __future__ import annotations

from datetime import UTC, date, datetime, timedelta


def test_equipment_checkout_conflict_overdue_history_csv_and_return(client):
    asset_id = "EQ-A105-002"
    due_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    checked_out = client.post(
        f"/api/equipment-checkout/assets/{asset_id}/checkout",
        json={
            "borrower": "Morgan Lee",
            "due_date": due_date,
            "handoff_note": "Camera body and spare battery",
        },
    )
    assert checked_out.status_code == 201
    loan = checked_out.json()

    conflict = client.post(
        f"/api/equipment-checkout/assets/{asset_id}/checkout",
        json={"borrower": "Sam Rivera", "due_date": date.today().isoformat()},
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["current_loan"]["id"] == loan["id"]
    assert detail["current_loan"]["borrower"] == "Morgan Lee"
    assert (
        detail["receipt_url"]
        == f"/api/equipment-checkout/loans/{loan['id']}/receipt.html"
    )

    detail_response = client.get(f"/api/equipment-checkout/assets/{asset_id}").json()
    assert detail_response["asset"]["availability"] == "checked_out"
    assert detail_response["asset"]["current_holder"] == "Morgan Lee"
    assert detail_response["asset"]["due_status"] == "overdue"
    assert detail_response["current_loan"]["id"] == loan["id"]
    assert (
        detail_response["history"][0]["handoff_note"] == "Camera body and spare battery"
    )
    search_result = client.get("/api/assets", params={"q": "Thermal"}).json()[0]
    assert search_result["availability"] == "checked_out"
    assert search_result["current_holder"] == "Morgan Lee"
    asset_page = client.get(f"/assets/{asset_id}").text
    assert "Morgan Lee" in asset_page
    assert "Overdue" in asset_page
    assert f"/api/equipment-checkout/loans/{loan['id']}/receipt.html" in asset_page
    overdue = client.get("/api/equipment-checkout/assets?availability=overdue").json()
    assert [asset["asset_id"] for asset in overdue] == [asset_id]
    assert asset_id in client.get("/api/equipment-checkout/loans.csv").text
    assert "Morgan Lee" in client.get(detail["receipt_url"]).text

    returned = client.post(
        f"/api/equipment-checkout/loans/{loan['id']}/return",
        json={"return_note": "Battery and case returned"},
    )
    assert returned.status_code == 200
    assert returned.json()["returned_at"]
    after_return = client.get(f"/api/equipment-checkout/assets/{asset_id}").json()
    assert after_return["current_loan"] is None
    assert after_return["asset"]["availability"] == "available"
    assert after_return["history"][0]["return_note"] == "Battery and case returned"


def test_equipment_checkout_rejects_invalid_due_date(client):
    response = client.post(
        "/api/equipment-checkout/assets/EQ-A105-002/checkout",
        json={"borrower": "Morgan Lee", "due_date": "2026-02-30"},
    )
    assert response.status_code == 422
    detail = client.get("/api/equipment-checkout/assets/EQ-A105-002").json()
    assert detail["current_loan"] is None


def test_equipment_due_date_window_boundaries(client):
    today = datetime.now(UTC).date()
    due_dates = {
        "EQ-A105-001": today,
        "EQ-A102-001": today + timedelta(days=7),
        "EQ-A105-002": today + timedelta(days=8),
    }
    for asset_id, due_date in due_dates.items():
        response = client.post(
            f"/api/equipment-checkout/assets/{asset_id}/checkout",
            json={"borrower": "Window check", "due_date": due_date.isoformat()},
        )
        assert response.status_code == 201

    assets = {
        asset["asset_id"]: asset
        for asset in client.get("/api/equipment-checkout/assets").json()
    }
    assert assets["EQ-A105-001"]["due_status"] == "upcoming"
    assert assets["EQ-A102-001"]["due_status"] == "upcoming"
    assert assets["EQ-A105-002"]["due_status"] is None
