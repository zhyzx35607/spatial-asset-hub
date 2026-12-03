"""Exercise room audit persistence and CSV export through a running API."""

from __future__ import annotations

import argparse
import sys

import httpx


def request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    payload: object | None = None,
) -> httpx.Response:
    response = client.request(method, path, json=payload)
    if response.is_error:
        raise RuntimeError(f"{method} {path} returned {response.status_code}: {response.text[:500]}")
    return response


def run(base_url: str, room_code: str, found_id: str, missing_id: str, unexpected_id: str) -> None:
    headers = {"X-Actor": "room.audit.smoke", "X-Role": "admin"}
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=15, headers=headers) as client:
        request(client, "GET", "/api/health")
        rooms = request(client, "GET", "/api/rooms").json()
        room = next((item for item in rooms if item["room_code"] == room_code), None)
        if room is None:
            raise RuntimeError(f"Room {room_code} was not found. Start the app with example data enabled.")

        # Exact lookup also proves the unexpected record is discoverable from the catalog.
        for asset_id in (found_id, missing_id, unexpected_id):
            item = request(client, "GET", f"/api/assets/{asset_id}").json()
            if item.get("asset_id") != asset_id:
                raise RuntimeError(f"Catalog lookup returned the wrong record for {asset_id}.")

        created = request(client, "POST", "/api/room-audits", payload={"room_id": room["id"]}).json()
        audit_id = int(created["id"])
        detail = request(client, "GET", f"/api/room-audits/{audit_id}").json()
        by_asset = {entry["asset_id"]: entry for entry in detail["entries"]}
        if found_id not in by_asset or missing_id not in by_asset:
            raise RuntimeError(f"{room_code} does not have both expected example assets.")

        request(
            client,
            "PATCH",
            f"/api/room-audits/{audit_id}/entries/{by_asset[found_id]['id']}",
            payload={"status": "found", "observation": "Smoke check: present and in good condition."},
        )
        partial = request(client, "GET", f"/api/room-audits/{audit_id}").json()
        if partial["counts"] != {"expected": 2, "found": 1, "not_found": 0, "pending": 1, "unexpected": 0}:
            raise RuntimeError(f"Partial audit counts were incorrect: {partial['counts']}.")

        resumed = request(client, "POST", "/api/room-audits", payload={"room_id": room["id"]}).json()
        if int(resumed["id"]) != audit_id:
            raise RuntimeError("Reopening an unfinished room audit created a second audit.")

        request(
            client,
            "PATCH",
            f"/api/room-audits/{audit_id}/entries/{by_asset[missing_id]['id']}",
            payload={"status": "not_found", "observation": "Smoke check: not in the room."},
        )
        request(
            client,
            "POST",
            f"/api/room-audits/{audit_id}/unexpected",
            payload={"asset_id": unexpected_id, "observation": "Smoke check: found beside the workbench."},
        )
        request(client, "POST", f"/api/room-audits/{audit_id}/complete")
        completed = request(client, "GET", f"/api/room-audits/{audit_id}").json()
        expected_counts = {"expected": 2, "found": 1, "not_found": 1, "pending": 0, "unexpected": 1}
        if completed["counts"] != expected_counts:
            raise RuntimeError(f"Completed audit counts were incorrect: {completed['counts']}.")
        if completed.get("status") != "completed":
            raise RuntimeError(f"Audit was not completed: {completed.get('status')}.")

        csv_text = request(client, "GET", f"/api/room-audits/{audit_id}/export.csv").text
        for value in (missing_id, unexpected_id, "Not Found", "Unexpected"):
            if value not in csv_text:
                raise RuntimeError(f"Discrepancy CSV is missing {value!r}.")

        # An audit records what staff saw; it does not change catalog assignments.
        found_asset = request(client, "GET", f"/api/assets/{found_id}").json()
        unexpected_asset = request(client, "GET", f"/api/assets/{unexpected_id}").json()
        if found_asset.get("assigned_room_code") != room_code or unexpected_asset.get("assigned_room_code") == room_code:
            raise RuntimeError("Completing the audit changed an asset's catalog assignment.")

        print(
            f"Room audit smoke passed for {room_code}: found=1, not_found=1, unexpected=1; "
            f"resumed audit {audit_id}, exported discrepancy CSV, catalog assignments unchanged."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Running SpatialAssetHub API")
    parser.add_argument("--room-code", default="A105", help="Seeded room used by the example")
    parser.add_argument("--found-id", default="EQ-A105-001", help="Expected asset recorded as found")
    parser.add_argument("--missing-id", default="EQ-A105-002", help="Expected asset recorded as missing")
    parser.add_argument("--unexpected-id", default="EQ-A102-001", help="Other-room asset recorded as unexpected")
    args = parser.parse_args()
    try:
        run(args.base_url, args.room_code, args.found_id, args.missing_id, args.unexpected_id)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError) as exc:
        print(f"Room audit smoke failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
