"""Room floor-plan images and equipment-position routes."""

from __future__ import annotations

import sqlite3
from pathlib import PurePath
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class PinPosition(BaseModel):
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)


class PinCreate(PinPosition):
    asset_id: str = Field(min_length=1, max_length=100)


def _pins(conn: sqlite3.Connection, map_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT p.id, p.asset_id, p.x, p.y, m.room_id,
                  a.name, a.asset_type, a.serial_number, a.condition_status,
                  l.id AS current_loan_id, l.borrower, l.due_date
           FROM room_floorplan_map_pins p
           JOIN room_floorplan_maps m ON m.id = p.map_id
           JOIN room_assets a ON a.asset_id = p.asset_id
           LEFT JOIN equipment_loans l
             ON l.asset_id = a.asset_id AND l.returned_at IS NULL
           WHERE p.map_id = ? ORDER BY p.asset_id""",
        (map_id,),
    ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "room_id": int(row["room_id"]),
            "asset_id": str(row["asset_id"]),
            "x": float(row["x"]),
            "y": float(row["y"]),
            "asset": {
                "id": str(row["asset_id"]),
                "asset_id": str(row["asset_id"]),
                "name": str(row["name"]),
                "asset_type": str(row["asset_type"]),
                "serial_number": str(row["serial_number"]),
                "condition_status": str(row["condition_status"]),
                "current_loan_id": int(row["current_loan_id"])
                if row["current_loan_id"] is not None
                else None,
                "borrower": str(row["borrower"]) if row["borrower"] is not None else None,
                "due_date": str(row["due_date"]) if row["due_date"] is not None else None,
                "asset_url": f"/assets/{quote(str(row['asset_id']), safe='')}",
            },
        }
        for row in rows
    ]


def _map_out(conn: sqlite3.Connection, row: sqlite3.Row, replaced: bool | None = None) -> dict:
    result = {
        "id": int(row["id"]),
        "room_id": int(row["room_id"]),
        "image_name": str(row["image_name"]),
        "image_url": f"/api/floorplan-maps/{int(row['id'])}/image",
        "pins": _pins(conn, int(row["id"])),
    }
    if replaced is not None:
        result["image_replaced"] = replaced
    return result


def register_floorplan_map_routes(app: FastAPI, get_db) -> None:
    manage_floorplans = app.state.qr_auth.require_roles("admin", "manager")
    read_floorplans = app.state.qr_auth.require_roles(
        "admin", "manager", "requester", "auditor"
    )

    @app.get("/api/rooms/{room_id}/floorplan-map", tags=["Room floor plans"])
    def get_map(
        room_id: int,
        _principal=Depends(read_floorplans),
        conn=Depends(get_db),
    ) -> dict | None:
        row = conn.execute(
            "SELECT * FROM room_floorplan_maps WHERE room_id = ?", (room_id,)
        ).fetchone()
        return _map_out(conn, row) if row is not None else None

    @app.post("/api/rooms/{room_id}/floorplan-map", tags=["Room floor plans"])
    async def upload_map(
        room_id: int,
        file: UploadFile = File(...),
        _principal=Depends(manage_floorplans),
        conn=Depends(get_db),
    ) -> dict:
        if conn.execute("SELECT 1 FROM rooms WHERE id = ?", (room_id,)).fetchone() is None:
            raise HTTPException(404, "Room does not exist.")
        mime = (file.content_type or "").lower()
        if mime not in IMAGE_TYPES:
            raise HTTPException(415, "Upload a PNG, JPEG, WebP, or GIF floor-plan image.")
        data = await file.read(MAX_IMAGE_BYTES + 1)
        if not data:
            raise HTTPException(422, "The floor-plan image is empty.")
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Floor-plan images must be 20 MB or smaller.")
        name = PurePath((file.filename or "floorplan").replace("\\", "/")).name
        existing = conn.execute(
            "SELECT id FROM room_floorplan_maps WHERE room_id = ?", (room_id,)
        ).fetchone()
        if existing is None:
            cursor = conn.execute(
                """INSERT INTO room_floorplan_maps (room_id, image_name, image_mime, image_data)
                   VALUES (?, ?, ?, ?)""",
                (room_id, name, mime, data),
            )
            map_id = int(cursor.lastrowid)
            replaced = False
        else:
            map_id = int(existing["id"])
            conn.execute(
                """UPDATE room_floorplan_maps
                   SET image_name = ?, image_mime = ?, image_data = ? WHERE id = ?""",
                (name, mime, data, map_id),
            )
            replaced = True
        row = conn.execute("SELECT * FROM room_floorplan_maps WHERE id = ?", (map_id,)).fetchone()
        return _map_out(conn, row, replaced)

    @app.get("/api/floorplan-maps/{map_id}/image", tags=["Room floor plans"])
    def get_image(
        map_id: int,
        _principal=Depends(read_floorplans),
        conn=Depends(get_db),
    ) -> Response:
        row = conn.execute(
            "SELECT image_data, image_mime FROM room_floorplan_maps WHERE id = ?", (map_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Floor plan does not exist.")
        return Response(
            content=bytes(row["image_data"]),
            media_type=str(row["image_mime"]),
            headers={"Cache-Control": "no-cache"},
        )

    @app.post(
        "/api/rooms/{room_id}/floorplan-map/pins",
        tags=["Room floor plans"],
        status_code=201,
    )
    def add_pin(
        room_id: int,
        request: PinCreate,
        _principal=Depends(manage_floorplans),
        conn=Depends(get_db),
    ) -> dict:
        map_row = conn.execute(
            "SELECT id FROM room_floorplan_maps WHERE room_id = ?", (room_id,)
        ).fetchone()
        if map_row is None:
            raise HTTPException(404, "Upload a floor plan before placing pins.")
        asset = conn.execute(
            "SELECT assigned_room_id FROM room_assets WHERE asset_id = ?", (request.asset_id,)
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "Asset does not exist.")
        if asset["assigned_room_id"] is None or int(asset["assigned_room_id"]) != room_id:
            raise HTTPException(422, "Choose an asset assigned to this room.")
        map_id = int(map_row["id"])
        try:
            cursor = conn.execute(
                """INSERT INTO room_floorplan_map_pins (map_id, asset_id, x, y)
                   VALUES (?, ?, ?, ?)""",
                (map_id, request.asset_id, request.x, request.y),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise HTTPException(409, "This asset already has a pin in the room.") from exc
            raise
        return next(pin for pin in _pins(conn, map_id) if pin["id"] == cursor.lastrowid)

    @app.put("/api/floorplan-map-pins/{pin_id}", tags=["Room floor plans"])
    def move_pin(
        pin_id: int,
        request: PinPosition,
        _principal=Depends(manage_floorplans),
        conn=Depends(get_db),
    ) -> dict:
        pin = conn.execute(
            "SELECT map_id FROM room_floorplan_map_pins WHERE id = ?", (pin_id,)
        ).fetchone()
        if pin is None:
            raise HTTPException(404, "Pin does not exist.")
        conn.execute(
            "UPDATE room_floorplan_map_pins SET x = ?, y = ? WHERE id = ?",
            (request.x, request.y, pin_id),
        )
        return next(
            item for item in _pins(conn, int(pin["map_id"])) if item["id"] == pin_id
        )

    @app.delete("/api/floorplan-map-pins/{pin_id}", tags=["Room floor plans"])
    def remove_pin(
        pin_id: int,
        _principal=Depends(manage_floorplans),
        conn=Depends(get_db),
    ) -> dict:
        result = conn.execute("DELETE FROM room_floorplan_map_pins WHERE id = ?", (pin_id,))
        if result.rowcount == 0:
            raise HTTPException(404, "Pin does not exist.")
        return {"removed": True, "pin_id": pin_id}
