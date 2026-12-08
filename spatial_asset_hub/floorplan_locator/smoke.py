"""Verify floor-plan pins against a running SpatialAssetHub API across restarts."""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

PIN_POSITIONS = ((0.25, 0.28), (0.5, 0.72), (0.76, 0.3))


def synthetic_floorplan_png() -> bytes:
    """Build a small synthetic floor plan without external image dependencies."""
    width, height = 480, 320
    pixels = bytearray([248, 247, 241] * width * height)
    wall = (43, 55, 67)

    def point(x: int, y: int) -> None:
        offset = (y * width + x) * 3
        pixels[offset : offset + 3] = bytes(wall)

    def vertical(x: int, top: int, bottom: int, thickness: int = 4) -> None:
        for wall_x in range(x, x + thickness):
            for y in range(top, bottom + 1):
                point(wall_x, y)

    def horizontal(y: int, left: int, right: int, thickness: int = 4) -> None:
        for wall_y in range(y, y + thickness):
            for x in range(left, right + 1):
                point(x, wall_y)

    horizontal(12, 12, 464)
    horizontal(304, 12, 464)
    vertical(12, 12, 304)
    vertical(464, 12, 304)
    vertical(156, 16, 125)
    vertical(156, 194, 300)
    vertical(320, 16, 125)
    vertical(320, 194, 300)
    horizontal(142, 16, 464)
    horizontal(174, 16, 464)

    scanlines = b"".join(
        b"\x00" + bytes(pixels[row * width * 3 : (row + 1) * width * 3])
        for row in range(height)
    )

    def chunk(kind: bytes, payload: bytes) -> bytes:
        value = kind + payload
        return struct.pack(">I", len(payload)) + value + struct.pack(">I", zlib.crc32(value))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )


def api_request(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    expected_status: int = 200,
    payload: object | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
) -> httpx.Response:
    response = client.request(method, path, json=payload, files=files)
    if response.status_code != expected_status:
        raise RuntimeError(
            f"{method} {path} returned {response.status_code}, expected "
            f"{expected_status}: {response.text[:500]}"
        )
    return response


def load_state(state_path: Path) -> dict[str, object]:
    if not state_path.exists():
        raise RuntimeError(f"Smoke state file does not exist: {state_path}. Run --phase prepare first.")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise RuntimeError("The smoke state file must contain a JSON object.")
    return state


def save_state(state_path: Path, state: dict[str, object]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def choose_floor_and_assets(client: httpx.Client) -> tuple[dict, list[dict]]:
    floors = api_request(client, "GET", "/api/floors").json()
    rooms = {
        int(room["id"]): room
        for room in api_request(client, "GET", "/api/rooms").json()
    }
    assets_by_floor: dict[int, list[dict]] = {}
    for asset in api_request(client, "GET", "/api/assets").json():
        room = rooms.get(asset["assigned_room_id"])
        if room is not None:
            assets_by_floor.setdefault(int(room["floor_id"]), []).append(asset)
    for floor in floors:
        assets = assets_by_floor.get(int(floor["id"]), [])
        if len(assets) >= len(PIN_POSITIONS):
            existing = api_request(
                client, "GET", f"/api/floors/{int(floor['id'])}/floorplan"
            ).json()
            if existing is None:
                return floor, assets[: len(PIN_POSITIONS)]
    raise RuntimeError(
        "No floor without a floor plan has at least three assigned catalog assets. "
        "Use a fresh seeded database or reuse a state file created by this smoke."
    )


def prepare_phase(client: httpx.Client, state_path: Path) -> dict[str, object]:
    image = synthetic_floorplan_png()
    image_hash = sha256(image).hexdigest()

    if state_path.exists():
        state = load_state(state_path)
        floor_id = int(state["floor_id"])
        asset_records = state["assets"]
        if not isinstance(asset_records, list) or len(asset_records) != len(PIN_POSITIONS):
            raise RuntimeError("Smoke state needs exactly three existing asset records.")
        floorplan = api_request(
            client, "GET", f"/api/floors/{floor_id}/floorplan"
        ).json()
        if floorplan is None:
            raise RuntimeError("The prepared floor plan is missing. Choose a new state file.")
        current_image = api_request(client, "GET", floorplan["image_url"])
        if sha256(current_image.content).hexdigest() != image_hash:
            raise RuntimeError(
                "The floor-plan image changed since this smoke state was created. "
                "Use a new state file to avoid replacing that image."
            )
        floor = next(
            (
                item
                for item in api_request(client, "GET", "/api/floors").json()
                if int(item["id"]) == floor_id
            ),
            None,
        )
        if floor is None:
            raise RuntimeError(f"Floor {floor_id} no longer exists.")
    else:
        floor, asset_records = choose_floor_and_assets(client)
        floor_id = int(floor["id"])
        state = {
            "floor_id": floor_id,
            "floor_label": floor["floor_label"],
            "assets": [
                {
                    "asset_id": str(asset["asset_id"]),
                    "name": str(asset["name"]),
                    "asset_type": str(asset["asset_type"]),
                    "assigned_room_code": str(asset["assigned_room_code"] or ""),
                }
                for asset in asset_records
            ],
            "pins": [],
            "image_sha256": image_hash,
        }
        uploaded = api_request(
            client,
            "POST",
            f"/api/floors/{floor_id}/floorplan",
            expected_status=200,
            files={"file": ("synthetic-floorplan.png", image, "image/png")},
        ).json()
        if uploaded["image_replaced"]:
            raise RuntimeError("The selected empty floor unexpectedly replaced an image.")
        state["floorplan_id"] = int(uploaded["id"])
        save_state(state_path, state)
        floorplan = uploaded

    if int(floorplan["id"]) != int(state["floorplan_id"]):
        raise RuntimeError("The floor-plan record changed since this smoke state was created.")

    current_pins = {str(pin["asset_id"]): pin for pin in floorplan["pins"]}
    stored_pins: list[dict[str, object]] = []
    for asset, (x, y) in zip(state["assets"], PIN_POSITIONS, strict=True):
        asset_id = str(asset["asset_id"])
        prior = current_pins.get(asset_id)
        if prior is None:
            pin = api_request(
                client,
                "POST",
                f"/api/floors/{floor_id}/floorplan/pins",
                expected_status=201,
                payload={"asset_id": asset_id, "x": x, "y": y},
            ).json()
        else:
            pin = api_request(
                client,
                "PUT",
                f"/api/floorplan-pins/{int(prior['id'])}",
                payload={"x": x, "y": y},
            ).json()
        stored_pins.append({"id": int(pin["id"]), "asset_id": asset_id, "x": x, "y": y})
        state["pins"] = stored_pins.copy()
        save_state(state_path, state)

    state["pins"] = stored_pins
    state["selected_asset_id"] = str(state["assets"][0]["asset_id"])
    state["image_sha256"] = image_hash
    save_state(state_path, state)
    return state


def verify_phase(client: httpx.Client, state_path: Path) -> None:
    state = load_state(state_path)
    floor_id = int(state["floor_id"])
    floorplan = api_request(
        client, "GET", f"/api/floors/{floor_id}/floorplan"
    ).json()
    if floorplan is None or int(floorplan["id"]) != int(state["floorplan_id"]):
        raise RuntimeError("The same floor-plan record did not persist after restart.")

    image_response = api_request(client, "GET", floorplan["image_url"])
    if image_response.headers.get("content-type", "").split(";", 1)[0] != "image/png":
        raise RuntimeError("The persisted floor-plan image is not served as a PNG.")
    if sha256(image_response.content).hexdigest() != state["image_sha256"]:
        raise RuntimeError("The floor-plan image bytes changed across the restart.")

    stored_pins = {int(pin["id"]): pin for pin in floorplan["pins"]}
    for expected in state["pins"]:
        pin_id = int(expected["id"])
        pin = stored_pins.get(pin_id)
        if pin is None:
            raise RuntimeError(f"Pin {pin_id} did not persist after restart.")
        if str(pin["asset_id"]) != str(expected["asset_id"]):
            raise RuntimeError(f"Pin {pin_id} is no longer associated with its existing asset.")
        if abs(float(pin["x"]) - float(expected["x"])) > 1e-9 or abs(
            float(pin["y"]) - float(expected["y"])
        ) > 1e-9:
            raise RuntimeError(f"Pin {pin_id} coordinates changed across the restart.")

    selected_id = str(state["selected_asset_id"])
    selected = next(asset for asset in state["assets"] if str(asset["asset_id"]) == selected_id)
    search_results = api_request(
        client, "GET", f"/api/assets?{urlencode({'q': selected_id})}"
    ).json()
    found = next((asset for asset in search_results if str(asset["asset_id"]) == selected_id), None)
    if found is None:
        raise RuntimeError(
            f"The existing asset catalog search did not find {selected['name']} ({selected_id})."
        )

    detail = api_request(client, "GET", f"/api/assets/{quote(selected_id, safe='')}").json()
    if str(detail["asset_id"]) != selected_id:
        raise RuntimeError("The existing asset detail does not match the pinned asset.")
    location = next(
        (pin for pin in floorplan["pins"] if str(pin["asset_id"]) == selected_id),
        None,
    )
    if location is None or int(location["id"]) != next(
        int(pin["id"]) for pin in state["pins"] if str(pin["asset_id"]) == selected_id
    ):
        raise RuntimeError("The searched asset does not navigate to its persisted floor-plan pin.")

    print(
        f"Floor-plan smoke passed after restart: found {selected_id} in the asset catalog, "
        f"opened its detail, and confirmed pin ({location['x']:.2f}, {location['y']:.2f}) "
        f"on floor {floor_id}; {len(state['pins'])} pins and the image persisted."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000", help="Running SpatialAssetHub URL")
    parser.add_argument(
        "--phase",
        choices=("prepare", "verify"),
        required=True,
        help="Prepare three existing assets, then verify their image and pins after restarting the API",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        required=True,
        help="User-chosen state file shared between prepare and verify phases",
    )
    args = parser.parse_args()

    try:
        with httpx.Client(
            base_url=args.base_url.rstrip("/"),
            timeout=20,
            headers={"X-Actor": "floorplan.smoke", "X-Role": "admin"},
        ) as client:
            api_request(client, "GET", "/api/health")
            if args.phase == "prepare":
                state = prepare_phase(client, args.state_file)
                print(
                    f"Prepared synthetic floor plan on floor {state['floor_id']} with assets "
                    f"{[asset['asset_id'] for asset in state['assets']]}. Restart the API, "
                    "then run --phase verify with the same state file."
                )
            else:
                verify_phase(client, args.state_file)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError, TypeError, StopIteration) as exc:
        print(f"Floor-plan smoke failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
