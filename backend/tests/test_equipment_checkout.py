from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

from app.main import create_app


def test_equipment_checkout_conflict_overdue_history_csv_and_return(client):
    asset_id = "EQ-A105-002"
    due_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    checked_out = client.post(
        f"/api/equipment-checkout/assets/{asset_id}/checkout",
        json={
            "borrower": "Morgan Lee",
            "due_date": due_date,
            "handoff_note": "Camera body and spare battery",
            "handled_by": "Jordan Kim",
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
    assert detail_response["current_loan"]["handled_by"] == "admin.test"
    assert (
        detail_response["history"][0]["handoff_note"] == "Camera body and spare battery"
    )
    search_result = client.get("/api/assets", params={"q": "Thermal"}).json()[0]
    assert search_result["availability"] == "checked_out"
    assert search_result["current_holder"] == "Morgan Lee"
    asset_page = client.get(f"/assets/{asset_id}").text
    assert "Morgan Lee" in asset_page
    assert "逾期" in asset_page
    assert due_date in asset_page
    assert "admin.test" in asset_page
    assert "Camera body and spare battery" in asset_page
    assert f"/api/equipment-checkout/loans/{loan['id']}/receipt.html" in asset_page
    assert f'id="equipment-return-form" data-loan-id="{loan["id"]}"' in asset_page
    assert 'name="handled_by" value="admin.test"' in asset_page
    assert '<form id="equipment-checkout-form"' not in asset_page
    overdue = client.get("/api/equipment-checkout/assets?availability=overdue").json()
    assert [asset["asset_id"] for asset in overdue] == [asset_id]
    assert asset_id in client.get("/api/equipment-checkout/loans.csv").text
    assert "Morgan Lee" in client.get(detail["receipt_url"]).text

    returned = client.post(
        f"/api/equipment-checkout/loans/{loan['id']}/return",
        json={"return_note": "Battery and case returned", "handled_by": "Taylor Wu"},
    )
    assert returned.status_code == 200
    assert returned.json()["returned_at"]
    after_return = client.get(f"/api/equipment-checkout/assets/{asset_id}").json()
    assert after_return["current_loan"] is None
    assert after_return["asset"]["availability"] == "available"
    assert after_return["history"][0]["return_note"] == "Battery and case returned"
    assert after_return["history"][0]["return_handled_by"] == "admin.test"
    returned_asset_page = client.get(f"/assets/{asset_id}").text
    assert "可借用" in returned_asset_page
    assert "当前借用人" not in returned_asset_page
    assert "借还记录" in returned_asset_page
    assert "Morgan Lee" in returned_asset_page
    assert "admin.test" in returned_asset_page
    assert "Taylor Wu" not in returned_asset_page
    assert "Battery and case returned" in returned_asset_page
    assert "Camera body and spare battery" in returned_asset_page
    assert loan["checked_out_at"] in returned_asset_page
    assert returned.json()["returned_at"] in returned_asset_page
    assert 'id="equipment-checkout-form"' in returned_asset_page
    assert 'name="due_date" type="date"' in returned_asset_page
    assert '<form id="equipment-return-form"' not in returned_asset_page


def test_equipment_loan_list_filters_and_filtered_csv(client):
    today = datetime.now(UTC).date()
    overdue_date = today - timedelta(days=1)
    upcoming_date = today + timedelta(days=2)
    overdue = client.post(
        "/api/equipment-checkout/assets/EQ-A105-001/checkout",
        json={
            "borrower": "林梅",
            "due_date": overdue_date.isoformat(),
            "handoff_note": "Tripod, case",
            "handled_by": "陈管理员",
        },
    )
    upcoming = client.post(
        "/api/equipment-checkout/assets/EQ-A102-001/checkout",
        json={"borrower": "林梅（团队）", "due_date": upcoming_date.isoformat()},
    )
    assert overdue.status_code == 201
    assert upcoming.status_code == 201

    filtered = client.get(
        "/api/equipment-checkout/loans",
        params={
            "borrower": "林梅",
            "due_from": overdue_date.isoformat(),
            "due_to": overdue_date.isoformat(),
            "status": "overdue",
        },
    )
    assert filtered.status_code == 200
    assert [loan["id"] for loan in filtered.json()] == [overdue.json()["id"]]
    assert filtered.json()[0]["handled_by"] == "admin.test"

    active = client.get(
        "/api/equipment-checkout/loans",
        params={"status": "checked_out", "borrower": "林梅"},
    ).json()
    assert {loan["id"] for loan in active} == {
        overdue.json()["id"],
        upcoming.json()["id"],
    }

    csv_response = client.get(
        "/api/equipment-checkout/loans.csv",
        params={"borrower": "林梅", "status": "overdue"},
    )
    assert csv_response.status_code == 200
    assert "handled_by" in csv_response.text.splitlines()[0]
    assert "林梅" in csv_response.text
    assert "Tripod, case" in csv_response.text
    assert "林梅（团队）" not in csv_response.text

    returned = client.post(
        f"/api/equipment-checkout/loans/{overdue.json()['id']}/return",
        json={"handled_by": "王管理员"},
    )
    assert returned.status_code == 200
    assert returned.json()["return_handled_by"] == "admin.test"
    returned_rows = client.get(
        "/api/equipment-checkout/loans", params={"status": "returned"}
    ).json()
    assert [loan["id"] for loan in returned_rows] == [overdue.json()["id"]]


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


def test_checkout_writes_require_an_allowed_session_and_ignore_forged_handlers(
    tmp_path, authenticated_client_factory
):
    app = create_app(db_path=tmp_path / "checkout-auth.db", seed=True)
    payload = {
        "borrower": "Morgan Lee",
        "due_date": (date.today() + timedelta(days=3)).isoformat(),
        "handled_by": "spoofed operator",
    }

    with TestClient(app) as anonymous:
        response = anonymous.post(
            "/api/equipment-checkout/assets/EQ-A105-002/checkout", json=payload
        )
    assert response.status_code == 401

    with authenticated_client_factory(
        app, "auditor.test", "synthetic-auditor-pass"
    ) as auditor:
        response = auditor.post(
            "/api/equipment-checkout/assets/EQ-A105-002/checkout", json=payload
        )
        assert response.status_code == 403

    with authenticated_client_factory(app) as admin:
        checked_out = admin.post(
            "/api/equipment-checkout/assets/EQ-A105-002/checkout", json=payload
        )
        assert checked_out.status_code == 201
        assert checked_out.json()["handled_by"] == "admin.test"

        returned = admin.post(
            f"/api/equipment-checkout/loans/{checked_out.json()['id']}/return",
            json={"handled_by": "spoofed return operator"},
        )
        assert returned.status_code == 200
        assert returned.json()["return_handled_by"] == "admin.test"
