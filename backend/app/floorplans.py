"""Floor-plan image and existing-equipment pin routes."""

import sqlite3
from pathlib import PurePath
from urllib.parse import quote

from fastapi import Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


class PinPosition(BaseModel):
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)


class PinCreate(PinPosition):
    asset_id: str = Field(min_length=1, max_length=100)


def _pin_rows(conn, floorplan_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            p.id, p.asset_id, p.x, p.y,
            p.floorplan_id, a.name, a.asset_type, a.serial_number,
            a.assigned_room_id, r.room_code AS assigned_room_code,
            r.room_name AS assigned_room_name,
            fp.floor_id, f.floor_label, b.id AS building_id, b.code AS building_code,
            b.name AS building_name
        FROM floorplan_pins p
        JOIN room_assets a ON a.asset_id = p.asset_id
        JOIN floorplans fp ON fp.id = p.floorplan_id
        JOIN floors f ON f.id = fp.floor_id
        JOIN buildings b ON b.id = f.building_id
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        WHERE p.floorplan_id = ?
        ORDER BY a.asset_id
        """,
        (floorplan_id,),
    ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "floorplan_id": int(row["floorplan_id"]),
            "asset_id": str(row["asset_id"]),
            "x": float(row["x"]),
            "y": float(row["y"]),
            "asset": {
                "id": str(row["asset_id"]),
                "asset_id": str(row["asset_id"]),
                "name": str(row["name"]),
                "asset_type": str(row["asset_type"]),
                "serial_number": str(row["serial_number"]),
                "asset_url": f"/assets/{quote(str(row['asset_id']), safe='')}",
                "assigned_room_id": int(row["assigned_room_id"])
                if row["assigned_room_id"] is not None
                else None,
                "assigned_room_code": str(row["assigned_room_code"])
                if row["assigned_room_code"] is not None
                else None,
                "assigned_room_name": str(row["assigned_room_name"])
                if row["assigned_room_name"] is not None
                else None,
                "floor_id": int(row["floor_id"]),
                "floor_label": str(row["floor_label"]),
                "building_id": int(row["building_id"]),
                "building_code": str(row["building_code"]),
                "building_name": str(row["building_name"]),
            },
        }
        for row in rows
    ]


def _floorplan_out(conn, row, image_replaced: bool | None = None) -> dict:
    result = {
        "id": int(row["id"]),
        "floor_id": int(row["floor_id"]),
        "image_name": str(row["image_name"]),
        "image_url": f"/api/floorplans/{int(row['id'])}/image",
        "pins": _pin_rows(conn, int(row["id"])),
    }
    if image_replaced is not None:
        result["image_replaced"] = image_replaced
    return result


def register_floorplan_routes(app, get_db):
    @app.get("/api/floors/{floor_id}/floorplan", tags=["Floor plans"])
    def get_floorplan(floor_id: int, conn=Depends(get_db)) -> dict | None:
        row = conn.execute(
            "SELECT * FROM floorplans WHERE floor_id = ?", (floor_id,)
        ).fetchone()
        if row is None:
            return None
        return _floorplan_out(conn, row)

    @app.post("/api/floors/{floor_id}/floorplan", tags=["Floor plans"])
    async def upload_floorplan(
        floor_id: int,
        file: UploadFile = File(...),
        conn=Depends(get_db),
    ) -> dict:
        if not conn.execute("SELECT 1 FROM floors WHERE id = ?", (floor_id,)).fetchone():
            raise HTTPException(404, "Floor does not exist.")
        mime = (file.content_type or "").lower()
        if mime not in IMAGE_TYPES:
            raise HTTPException(415, "Upload a PNG, JPEG, WebP, or GIF floor-plan image.")
        image_data = await file.read(MAX_IMAGE_BYTES + 1)
        if not image_data:
            raise HTTPException(422, "The floor-plan image is empty.")
        if len(image_data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Floor-plan images must be 20 MB or smaller.")

        existing = conn.execute(
            "SELECT * FROM floorplans WHERE floor_id = ?", (floor_id,)
        ).fetchone()
        image_name = PurePath((file.filename or "floorplan").replace("\\", "/")).name
        if existing is None:
            cursor = conn.execute(
                """INSERT INTO floorplans (floor_id, image_name, image_mime, image_data)
                   VALUES (?, ?, ?, ?)""",
                (floor_id, image_name, mime, image_data),
            )
            floorplan_id = int(cursor.lastrowid)
            replaced = False
        else:
            floorplan_id = int(existing["id"])
            conn.execute(
                """UPDATE floorplans SET image_name = ?, image_mime = ?, image_data = ?
                   WHERE id = ?""",
                (image_name, mime, image_data, floorplan_id),
            )
            replaced = True
        row = conn.execute(
            "SELECT * FROM floorplans WHERE id = ?", (floorplan_id,)
        ).fetchone()
        return _floorplan_out(conn, row, image_replaced=replaced)

    @app.get("/api/floorplans/{floorplan_id}/image", tags=["Floor plans"])
    def floorplan_image(floorplan_id: int, conn=Depends(get_db)) -> Response:
        row = conn.execute(
            "SELECT image_data, image_mime FROM floorplans WHERE id = ?",
            (floorplan_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Floor plan does not exist.")
        return Response(
            content=bytes(row["image_data"]),
            media_type=str(row["image_mime"]),
            headers={"Cache-Control": "no-cache"},
        )

    @app.post(
        "/api/floors/{floor_id}/floorplan/pins",
        tags=["Floor plans"],
        status_code=201,
    )
    def create_pin(floor_id: int, request: PinCreate, conn=Depends(get_db)) -> dict:
        floorplan = conn.execute(
            "SELECT id FROM floorplans WHERE floor_id = ?", (floor_id,)
        ).fetchone()
        if floorplan is None:
            raise HTTPException(404, "Upload a floor plan before placing pins.")
        asset = conn.execute(
            """SELECT r.floor_id
               FROM room_assets a
               LEFT JOIN rooms r ON r.id = a.assigned_room_id
               WHERE a.asset_id = ?""",
            (request.asset_id,),
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "Asset does not exist.")
        if asset["floor_id"] is not None and int(asset["floor_id"]) != floor_id:
            raise HTTPException(422, "Choose an asset assigned to this floor.")
        try:
            cursor = conn.execute(
                """INSERT INTO floorplan_pins (floorplan_id, asset_id, x, y)
                   VALUES (?, ?, ?, ?)""",
                (int(floorplan["id"]), request.asset_id, request.x, request.y),
            )
        except sqlite3.IntegrityError as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise HTTPException(409, "This asset already has a pin on the floor.") from exc
            raise
        return next(
            pin for pin in _pin_rows(conn, int(floorplan["id"]))
            if pin["id"] == int(cursor.lastrowid)
        )

    @app.put("/api/floorplan-pins/{pin_id}", tags=["Floor plans"])
    def update_pin(pin_id: int, request: PinPosition, conn=Depends(get_db)) -> dict:
        pin = conn.execute(
            "SELECT floorplan_id FROM floorplan_pins WHERE id = ?", (pin_id,)
        ).fetchone()
        if pin is None:
            raise HTTPException(404, "Pin does not exist.")
        conn.execute(
            "UPDATE floorplan_pins SET x = ?, y = ? WHERE id = ?",
            (request.x, request.y, pin_id),
        )
        return next(
            item for item in _pin_rows(conn, int(pin["floorplan_id"]))
            if item["id"] == pin_id
        )

    @app.delete("/api/floorplan-pins/{pin_id}", tags=["Floor plans"])
    def delete_pin(pin_id: int, conn=Depends(get_db)) -> dict:
        cursor = conn.execute("DELETE FROM floorplan_pins WHERE id = ?", (pin_id,))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Pin does not exist.")
        return {"removed": True, "pin_id": pin_id}
