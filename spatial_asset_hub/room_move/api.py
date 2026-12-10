"""房间设备批量搬迁与位置变更记录接口。"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, model_validator


class BatchMoveRequest(BaseModel):
    source_room_id: int = Field(gt=0)
    target_room_id: int = Field(gt=0)
    asset_ids: list[str] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_batch(self) -> BatchMoveRequest:
        if self.source_room_id == self.target_room_id:
            raise ValueError("目标房间必须与当前房间不同。")
        if any(not asset_id.strip() for asset_id in self.asset_ids):
            raise ValueError("设备编号不能为空。")
        if len(set(self.asset_ids)) != len(self.asset_ids):
            raise ValueError("同一批次中不能重复选择设备。")
        return self


def _room_dict(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "room_code": str(row["room_code"]),
        "room_name": str(row["room_name"]),
    }


def _movement_dict(row: sqlite3.Row) -> dict:
    return {
        "id": int(row["id"]),
        "asset_id": str(row["asset_id"]),
        "moved_at": str(row["moved_at"]),
        "source_room_id": int(row["source_room_id"])
        if row["source_room_id"] is not None
        else None,
        "source_room_code": str(row["source_room_code"]),
        "source_room_name": str(row["source_room_name"]),
        "target_room_id": int(row["target_room_id"])
        if row["target_room_id"] is not None
        else None,
        "target_room_code": str(row["target_room_code"]),
        "target_room_name": str(row["target_room_name"]),
        "actor": str(row["actor"]),
        "source_room": {
            "id": int(row["source_room_id"])
            if row["source_room_id"] is not None
            else None,
            "room_code": str(row["source_room_code"]),
            "room_name": str(row["source_room_name"]),
        },
        "target_room": {
            "id": int(row["target_room_id"])
            if row["target_room_id"] is not None
            else None,
            "room_code": str(row["target_room_code"]),
            "room_name": str(row["target_room_name"]),
        },
    }


def _asset_movements(conn: sqlite3.Connection, asset_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT * FROM asset_movements
           WHERE asset_id = ? ORDER BY moved_at DESC, id DESC LIMIT 100""",
        (asset_id,),
    ).fetchall()
    return [_movement_dict(row) for row in rows]


def register_room_move_routes(app, get_db, get_actor, auth) -> None:
    @app.post("/api/asset-movements", tags=["设备搬迁"])
    def move_assets(
        request: BatchMoveRequest,
        actor_ctx=Depends(get_actor),
        conn=Depends(get_db),
    ) -> dict:
        actor, role = actor_ctx
        if role.value not in {"admin", "manager"}:
            raise HTTPException(403, "只有管理员或负责人可以批量搬迁设备。")

        conn.execute("BEGIN IMMEDIATE")
        room_rows = conn.execute(
            "SELECT * FROM rooms WHERE id IN (?, ?)",
            (request.source_room_id, request.target_room_id),
        ).fetchall()
        rooms = {int(row["id"]): row for row in room_rows}
        if request.source_room_id not in rooms:
            raise HTTPException(404, "当前房间不存在。")
        if request.target_room_id not in rooms:
            raise HTTPException(404, "目标房间不存在。")

        placeholders = ", ".join("?" for _ in request.asset_ids)
        rows = conn.execute(
            f"""SELECT asset_id, name, asset_type, serial_number, assigned_room_id
                FROM room_assets WHERE asset_id IN ({placeholders})""",
            request.asset_ids,
        ).fetchall()
        assets = {str(row["asset_id"]): row for row in rows}
        missing = [asset_id for asset_id in request.asset_ids if asset_id not in assets]
        if missing:
            raise HTTPException(
                404,
                {"message": "部分设备不存在。", "asset_ids": missing},
            )
        misplaced = [
            asset_id
            for asset_id, row in assets.items()
            if row["assigned_room_id"] != request.source_room_id
        ]
        if misplaced:
            raise HTTPException(
                409,
                {
                    "message": "部分设备已不在当前房间，请刷新清单后重试。",
                    "asset_ids": misplaced,
                },
            )

        source_room = _room_dict(rooms[request.source_room_id])
        target_room = _room_dict(rooms[request.target_room_id])
        moved_at = datetime.now(UTC).replace(microsecond=0).isoformat()
        conn.execute(
            f"UPDATE room_assets SET assigned_room_id = ? WHERE asset_id IN ({placeholders})",
            [request.target_room_id, *request.asset_ids],
        )
        conn.executemany(
            """INSERT INTO asset_movements (
                   asset_id, source_room_id, source_room_code, source_room_name,
                   target_room_id, target_room_code, target_room_name, moved_at, actor
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    asset_id,
                    request.source_room_id,
                    source_room["room_code"],
                    source_room["room_name"],
                    request.target_room_id,
                    target_room["room_code"],
                    target_room["room_name"],
                    moved_at,
                    actor,
                )
                for asset_id in request.asset_ids
            ],
        )
        conn.execute(
            """DELETE FROM room_floorplan_map_pins
               WHERE asset_id IN (""" + placeholders + ")",
            request.asset_ids,
        )
        conn.execute(
            """DELETE FROM floorplan_pins
               WHERE asset_id IN (""" + placeholders + ")",
            request.asset_ids,
        )
        conn.commit()
        return {
            "moved_at": moved_at,
            "source_room": source_room,
            "target_room": target_room,
            "assets": [
                {
                    "asset_id": asset_id,
                    "name": str(assets[asset_id]["name"]),
                    "asset_type": str(assets[asset_id]["asset_type"]),
                    "serial_number": str(assets[asset_id]["serial_number"]),
                }
                for asset_id in request.asset_ids
            ],
        }

    @app.get("/api/assets/{asset_id}/movements", tags=["设备搬迁"])
    def list_asset_movements(
        asset_id: str,
        conn=Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> list[dict]:
        if not conn.execute(
            "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone():
            raise HTTPException(404, "设备不存在。")
        return _asset_movements(conn, asset_id)
