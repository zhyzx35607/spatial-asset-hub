from __future__ import annotations

from datetime import date, timedelta


def test_checkout_history_due_views_and_returned_availability(client):
    rooms = client.get("/api/rooms").json()
    overdue_room, upcoming_room = rooms[:2]

    overdue = client.post(
        f"/api/checkout/assets/{overdue_room['id']}/checkout",
        json={
            "borrower": "Avery Morgan",
            "due_date": (date.today() - timedelta(days=1)).isoformat(),
            "handoff_note": "Camera kit and charger",
        },
    )
    assert overdue.status_code == 201
    overdue_loan = overdue.json()

    duplicate = client.post(
        f"/api/checkout/assets/{overdue_room['id']}/checkout",
        json={
            "borrower": "Jordan Lee",
            "due_date": (date.today() + timedelta(days=1)).isoformat(),
        },
    )
    assert duplicate.status_code == 409

    upcoming = client.post(
        f"/api/checkout/assets/{upcoming_room['id']}/checkout",
        json={
            "borrower": "Jordan Lee",
            "due_date": (date.today() + timedelta(days=1)).isoformat(),
            "handoff_note": "Portable display",
        },
    )
    assert upcoming.status_code == 201
    upcoming_loan = upcoming.json()

    history = client.get(f"/api/checkout/assets/{overdue_room['id']}").json()
    assert history["current_loan"]["id"] == overdue_loan["id"]
    assert history["history"][0]["handoff_note"] == "Camera kit and charger"
    assert history["asset"]["current_holder"] == "Avery Morgan"

    overdue_rows = client.get("/api/checkout/due?view=overdue").json()
    upcoming_rows = client.get("/api/checkout/due?view=upcoming").json()
    assert overdue_room["id"] in {row["room_id"] for row in overdue_rows}
    assert upcoming_room["id"] in {row["room_id"] for row in upcoming_rows}

    receipt = client.get(f"/api/checkout/loans/{overdue_loan['id']}/receipt.html")
    assert receipt.status_code == 200
    assert "Avery Morgan" in receipt.text
    current_loans = client.get("/api/checkout/loans.csv")
    assert upcoming_room["room_code"] in current_loans.text

    returned = client.post(
        f"/api/checkout/loans/{overdue_loan['id']}/return",
        json={"return_note": "Complete, charger included"},
    )
    assert returned.status_code == 200
    assert returned.json()["returned_at"]

    after_return = client.get(f"/api/checkout/assets/{overdue_room['id']}").json()
    assert after_return["current_loan"] is None
    assert after_return["asset"]["availability"] == "available"
    assert after_return["history"][0]["return_note"] == "Complete, charger included"
    available = client.get("/api/checkout/assets?availability=available").json()
    assert overdue_room["id"] in {room["id"] for room in available}
    catalog_room = client.get(f"/api/rooms/{overdue_room['id']}").json()
    assert catalog_room["availability"] == "available"
    assert client.get(f"/api/checkout/assets/{upcoming_room['id']}").json()["current_loan"]["id"] == upcoming_loan["id"]
