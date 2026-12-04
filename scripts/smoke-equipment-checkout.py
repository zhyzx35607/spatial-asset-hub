#!/usr/bin/env python3
"""Exercise equipment checkout across API sessions and an app restart.

Run ``--phase checkout``, restart the API against the same database, then run
``--phase return`` with the same state file.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener


class ApiSession:
    """A small independent HTTP client; separate instances model separate users."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.opener = build_opener()

    def request(
        self, method: str, path: str, payload: dict | None = None
    ) -> tuple[int, str, str]:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=15) as response:
                return (
                    response.status,
                    response.read().decode("utf-8"),
                    response.headers.get("Content-Type", ""),
                )
        except HTTPError as response:
            return (
                response.code,
                response.read().decode("utf-8"),
                response.headers.get("Content-Type", ""),
            )

    def json(
        self, method: str, path: str, payload: dict | None = None
    ) -> tuple[int, object]:
        status, body, _ = self.request(method, path, payload)
        try:
            return status, json.loads(body)
        except json.JSONDecodeError as exc:
            raise AssertionError(
                f"{method} {path} returned non-JSON HTTP {status}: {body[:300]}"
            ) from exc

    def ok_json(self, method: str, path: str, payload: dict | None = None) -> object:
        status, body = self.json(method, path, payload)
        assert 200 <= status < 300, f"{method} {path}: HTTP {status}: {body}"
        return body


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def checkout_phase(base_url: str, state_path: Path, asset_id: str) -> None:
    borrower = "Equipment checkout smoke"
    due_date = (date.today() - timedelta(days=1)).isoformat()
    checkout_session = ApiSession(base_url)
    observer_session = ApiSession(base_url)

    available = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=available"
    )
    require(
        isinstance(available, list) and available,
        "No available existing asset records found",
    )
    asset = next((item for item in available if item["asset_id"] == asset_id), None)
    require(asset is not None, f"Asset {asset_id} is not currently available")
    asset_id = str(asset["asset_id"])
    encoded_asset_id = quote(asset_id, safe="")
    checkout = checkout_session.ok_json(
        "POST",
        f"/api/equipment-checkout/assets/{encoded_asset_id}/checkout",
        {"borrower": borrower, "due_date": due_date, "handoff_note": "smoke handover"},
    )
    loan_id = int(checkout["id"])
    require(
        checkout["borrower"] == borrower, "Checkout response did not preserve borrower"
    )
    require(
        checkout["handoff_note"] == "smoke handover",
        "Checkout response did not preserve handover note",
    )

    # A fresh client reads the loan and attempts the same real checkout action.
    detail = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(
        detail["current_loan"]["id"] == loan_id,
        "A second session did not see the active loan",
    )
    require(
        detail["asset"]["current_holder"] == borrower,
        "Asset detail did not show its current borrower",
    )
    status, conflict = observer_session.json(
        "POST",
        f"/api/equipment-checkout/assets/{encoded_asset_id}/checkout",
        {"borrower": "Second checkout session", "due_date": due_date},
    )
    require(
        status == 409,
        f"Second checkout should return HTTP 409, got {status}: {conflict}",
    )
    conflict_detail = conflict.get("detail", {}) if isinstance(conflict, dict) else {}
    require(
        conflict_detail.get("current_loan", {}).get("id") == loan_id,
        "Second checkout response did not identify the existing loan",
    )
    require(
        conflict_detail.get("receipt_url")
        == f"/api/equipment-checkout/loans/{loan_id}/receipt.html",
        "Second checkout response did not link directly to the existing loan receipt",
    )

    catalog = checkout_session.ok_json("GET", "/api/equipment-checkout/assets")
    catalog_asset = next(item for item in catalog if item["asset_id"] == asset_id)
    require(
        catalog_asset["availability"] == "checked_out",
        "Catalog did not mark the asset checked out",
    )
    require(
        catalog_asset["current_holder"] == borrower, "Catalog did not show the borrower"
    )
    overdue_assets = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=overdue"
    )
    require(
        asset_id in {item["asset_id"] for item in overdue_assets},
        "Overdue asset filter omitted the loan",
    )
    overdue_loans = checkout_session.ok_json(
        "GET", "/api/equipment-checkout/due?view=overdue"
    )
    require(
        loan_id
        in {
            int(item["loan_id"] if item.get("loan_id") is not None else item["id"])
            for item in overdue_loans
        },
        "Overdue loans view omitted the loan",
    )
    receipt_status, receipt, _ = observer_session.request(
        "GET", f"/api/equipment-checkout/loans/{loan_id}/receipt.html"
    )
    require(
        receipt_status == 200 and borrower in receipt,
        "Direct loan receipt did not open",
    )
    csv_status, csv_body, _ = checkout_session.request(
        "GET", "/api/equipment-checkout/loans.csv"
    )
    require(csv_status == 200, f"Current-loans CSV returned HTTP {csv_status}")
    rows = list(csv.DictReader(io.StringIO(csv_body)))
    require(
        any(row["loan_id"] == str(loan_id) for row in rows),
        "CSV omitted the active loan",
    )

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {"asset_id": asset_id, "loan_id": loan_id, "borrower": borrower}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"PASS checkout: asset {asset_id}, loan {loan_id}; second session, conflict link, overdue view, and CSV verified"
    )
    print(
        f"Restart the API with the same database, then run --phase return --state-file {state_path}"
    )


def return_phase(base_url: str, state_path: Path) -> None:
    require(state_path.is_file(), f"State file not found: {state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    asset_id = str(state["asset_id"])
    loan_id = int(state["loan_id"])
    encoded_asset_id = quote(asset_id, safe="")
    observer_session = ApiSession(base_url)
    return_session = ApiSession(base_url)

    detail = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(
        detail["current_loan"]["id"] == loan_id,
        "The active loan did not survive the API restart",
    )
    require(
        detail["current_loan"]["borrower"] == state["borrower"],
        "Restarted app returned the wrong borrower",
    )
    returned = return_session.ok_json(
        "POST",
        f"/api/equipment-checkout/loans/{loan_id}/return",
        {"return_note": "smoke return complete"},
    )
    require(bool(returned["returned_at"]), "Return response did not record returned_at")

    after_return = observer_session.ok_json(
        "GET", f"/api/equipment-checkout/assets/{encoded_asset_id}"
    )
    require(after_return["current_loan"] is None, "Returned loan still appears active")
    require(
        after_return["asset"]["availability"] == "available",
        "Returned asset is not available",
    )
    require(
        after_return["history"][0]["return_note"] == "smoke return complete",
        "Return note was not saved",
    )
    available = observer_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=available"
    )
    require(
        asset_id in {item["asset_id"] for item in available},
        "Available filter omitted the returned asset",
    )
    overdue = observer_session.ok_json(
        "GET", "/api/equipment-checkout/assets?availability=overdue"
    )
    require(
        asset_id not in {item["asset_id"] for item in overdue},
        "Returned asset still appears in overdue filter",
    )
    overdue_loans = observer_session.ok_json(
        "GET", "/api/equipment-checkout/due?view=overdue"
    )
    require(
        loan_id
        not in {
            int(item["loan_id"] if item.get("loan_id") is not None else item["id"])
            for item in overdue_loans
        },
        "Returned loan still appears in overdue list",
    )
    csv_status, csv_body, _ = observer_session.request(
        "GET", "/api/equipment-checkout/loans.csv"
    )
    require(csv_status == 200, f"Current-loans CSV returned HTTP {csv_status}")
    rows = list(csv.DictReader(io.StringIO(csv_body)))
    require(
        all(row["loan_id"] != str(loan_id) for row in rows),
        "Returned loan remains in current-loans CSV",
    )
    print(
        f"PASS return: loan {loan_id} survived restart, was returned, and asset {asset_id} is available"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Running SpatialAssetHub API base URL",
    )
    parser.add_argument("--phase", choices=("checkout", "return"), default="checkout")
    parser.add_argument(
        "--state-file", type=Path, default=Path(".tmp/equipment-checkout-smoke.json")
    )
    parser.add_argument(
        "--asset-id",
        default="EQ-A105-002",
        help="Existing room asset ID to check out (default: EQ-A105-002, the seeded camera)",
    )
    args = parser.parse_args()
    try:
        if args.phase == "checkout":
            checkout_phase(args.base_url, args.state_file, args.asset_id)
        else:
            return_phase(args.base_url, args.state_file)
    except (AssertionError, KeyError, OSError, TypeError, ValueError, URLError) as exc:
        print(f"FAIL equipment checkout smoke: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
