"""Exercise room checkout through the running SpatialAssetHub API."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx


def api_request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    expected_status: int = 200,
    payload: object | None = None,
) -> httpx.Response:
    response = client.request(method, path, json=payload)
    if response.status_code != expected_status:
        raise RuntimeError(
            f"{method} {path} returned {response.status_code}, expected "
            f"{expected_status}: {response.text[:500]}"
        )
    return response


def create_development_assets(client: httpx.Client, run_id: str) -> list[dict[str, object]]:
    floors = api_request(client, "GET", "/api/floors").json()
    if not floors:
        raise RuntimeError("The development database has no floors. Start the app with demo seeding enabled.")
    floor_id = int(floors[0]["id"])
    room_codes = [f"SMK-{run_id}-1", f"SMK-{run_id}-2"]
    payload = [
        {
            "room_code": code,
            "room_name": f"Checkout smoke asset {index}",
            "gross_area_sqm": 12,
            "usable_area_sqm": 10,
            "asset_original_value": 1000,
        }
        for index, code in enumerate(room_codes, start=1)
    ]
    api_request(
        client,
        "POST",
        f"/api/floors/{floor_id}/rooms/batch",
        expected_status=201,
        payload=payload,
    )
    rooms = api_request(client, "GET", "/api/rooms").json()
    by_code = {room["room_code"]: room for room in rooms}
    if any(code not in by_code for code in room_codes):
        raise RuntimeError("The imported development assets were not returned by the catalog API.")
    return [by_code[code] for code in room_codes]


def checkout_phase(client: httpx.Client, state_path: Path) -> dict[str, object]:
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + uuid4().hex[:6]
    rooms = create_development_assets(client, run_id)
    overdue_due_date = (date.today() - timedelta(days=1)).isoformat()
    upcoming_due_date = (date.today() + timedelta(days=1)).isoformat()

    overdue_loan = api_request(
        client,
        "POST",
        f"/api/checkout/assets/{rooms[0]['id']}/checkout",
        expected_status=201,
        payload={
            "borrower": "Checkout Smoke Borrower",
            "due_date": overdue_due_date,
            "handoff_note": "Smoke test handoff, overdue persistence check",
        },
    ).json()
    api_request(
        client,
        "POST",
        f"/api/checkout/assets/{rooms[0]['id']}/checkout",
        expected_status=409,
        payload={
            "borrower": "Second Checkout Attempt",
            "due_date": upcoming_due_date,
            "handoff_note": "Must be rejected while the first loan is active",
        },
    )
    upcoming_loan = api_request(
        client,
        "POST",
        f"/api/checkout/assets/{rooms[1]['id']}/checkout",
        expected_status=201,
        payload={
            "borrower": "Checkout Smoke Borrower",
            "due_date": upcoming_due_date,
            "handoff_note": "Smoke test handoff, upcoming return check",
        },
    ).json()

    for room, loan in zip(rooms, (overdue_loan, upcoming_loan), strict=True):
        detail = api_request(client, "GET", f"/api/checkout/assets/{room['id']}").json()
        if detail["current_loan"]["id"] != loan["id"] or not detail["history"]:
            raise RuntimeError(f"Checkout history was not recorded for {room['room_code']}.")

    overdue_rows = api_request(client, "GET", "/api/checkout/due?view=overdue").json()
    upcoming_rows = api_request(client, "GET", "/api/checkout/due?view=upcoming").json()
    if int(rooms[0]["id"]) not in {int(row["room_id"]) for row in overdue_rows}:
        raise RuntimeError("The past-due development asset is missing from the overdue view.")
    if int(rooms[1]["id"]) not in {int(row["room_id"]) for row in upcoming_rows}:
        raise RuntimeError("The future-due development asset is missing from the upcoming view.")

    csv_response = api_request(client, "GET", "/api/checkout/loans.csv")
    if not all(str(room["room_code"]) in csv_response.text for room in rooms):
        raise RuntimeError("The current-loans CSV does not include both checked-out assets.")
    receipt = api_request(client, "GET", f"/api/checkout/loans/{overdue_loan['id']}/receipt.html")
    if "Checkout Smoke Borrower" not in receipt.text:
        raise RuntimeError("The printable handoff receipt does not include the borrower.")

    state = {
        "rooms": [{"id": int(room["id"]), "room_code": room["room_code"]} for room in rooms],
        "loan_ids": [int(overdue_loan["id"]), int(upcoming_loan["id"])],
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def return_phase(client: httpx.Client, state_path: Path) -> None:
    if not state_path.exists():
        raise RuntimeError(f"Smoke state file does not exist: {state_path}. Run with --phase checkout first.")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    rooms = state["rooms"]
    loan_ids = state["loan_ids"]
    first = rooms[0]

    detail_before_return = api_request(client, "GET", f"/api/checkout/assets/{first['id']}").json()
    loan_before_return = detail_before_return["current_loan"]
    if int(loan_before_return["id"]) != int(loan_ids[0]):
        raise RuntimeError("The same active loan was not present after the application restart.")
    api_request(
        client,
        "POST",
        f"/api/checkout/loans/{loan_ids[0]}/return",
        expected_status=200,
        payload={"return_note": "Smoke test return after application restart"},
    )

    detail_after_return = api_request(client, "GET", f"/api/checkout/assets/{first['id']}").json()
    if detail_after_return["current_loan"] is not None:
        raise RuntimeError("The returned asset still has an active loan.")
    if detail_after_return["asset"]["availability"] != "available":
        raise RuntimeError("The returned asset is not marked available in the catalog.")
    if not any(int(loan["id"]) == int(loan_ids[0]) and loan["returned_at"] for loan in detail_after_return["history"]):
        raise RuntimeError("The returned loan is missing from checkout history.")

    available_rows = api_request(client, "GET", "/api/checkout/assets?availability=available").json()
    if int(first["id"]) not in {int(room["id"]) for room in available_rows}:
        raise RuntimeError("The returned asset is missing from the available catalog filter.")
    active_rows = api_request(client, "GET", "/api/checkout/due?view=upcoming").json()
    second_loan = api_request(client, "GET", f"/api/checkout/assets/{rooms[1]['id']}").json()["current_loan"]
    if int(second_loan["id"]) != int(loan_ids[1]) or int(rooms[1]["id"]) not in {
        int(row["room_id"]) for row in active_rows
    }:
        raise RuntimeError("The second loan did not remain active and visible after restart.")

    print(
        f"Checkout smoke passed: returned loan {loan_ids[0]} for {first['room_code']}; "
        f"loan {loan_ids[1]} for {rooms[1]['room_code']} remains active."
    )
    state_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000", help="Running SpatialAssetHub URL")
    parser.add_argument(
        "--phase",
        choices=("all", "checkout", "return"),
        default="all",
        help="Run both phases, create loans, or record the return after restarting the app",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=Path.cwd() / ".checkout-smoke-state.json",
        help="State shared by checkout and return phases",
    )
    args = parser.parse_args()

    try:
        with httpx.Client(
            base_url=args.base_url.rstrip("/"),
            timeout=15,
            headers={"X-Actor": "checkout.smoke", "X-Role": "admin"},
        ) as client:
            api_request(client, "GET", "/api/health")
            if args.phase in {"all", "checkout"}:
                state = checkout_phase(client, args.state_file)
                print(
                    f"Created development assets {[room['room_code'] for room in state['rooms']]} "
                    f"and active loans {state['loan_ids']}."
                )
            if args.phase in {"all", "return"}:
                return_phase(client, args.state_file)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError) as exc:
        print(f"Checkout smoke failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
