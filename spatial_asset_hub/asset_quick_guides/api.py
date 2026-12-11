"""Read and maintain short operating guides and manual links for assets."""

from __future__ import annotations

import sqlite3
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ManualLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("手册标题不能为空。")
        return title

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        url = value.strip()
        if not url or any(ord(char) < 32 for char in url) or "\\" in url:
            raise ValueError("手册链接格式无效。")
        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise ValueError("手册链接格式无效。") from exc
        external = parsed.scheme in {"http", "https"} and bool(parsed.netloc)
        local = not parsed.scheme and not parsed.netloc and parsed.path.startswith("/") and not parsed.path.startswith("//")
        if not external and not local:
            raise ValueError("手册链接仅支持 http、https 或站内绝对路径。")
        if parsed.username or parsed.password:
            raise ValueError("手册链接不能包含账号信息。")
        return url


class QuickGuideUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: str = Field(default="", max_length=12000)
    manuals: list[ManualLink] = Field(default_factory=list, max_length=50)


def _guide_out(conn: sqlite3.Connection, asset_id: str) -> dict:
    guide = conn.execute(
        "SELECT instructions FROM asset_quick_guides WHERE asset_id = ?",
        (asset_id,),
    ).fetchone()
    manuals = conn.execute(
        """SELECT title, url FROM asset_quick_guide_manuals
           WHERE asset_id = ? ORDER BY position ASC""",
        (asset_id,),
    ).fetchall()
    return {
        "asset_id": asset_id,
        "instructions": str(guide["instructions"]) if guide else "",
        "manuals": [{"title": str(row["title"]), "url": str(row["url"])} for row in manuals],
    }


def register_asset_quick_guide_routes(app, get_db, auth) -> None:
    DbConn = Annotated[sqlite3.Connection, Depends(get_db)]

    @app.get("/api/assets/{asset_id:path}/quick-guide", tags=["Assets"])
    def get_quick_guide(
        asset_id: str,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict:
        if conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail=f"资产 {asset_id} 不存在。")
        return _guide_out(conn, asset_id)

    @app.put("/api/assets/{asset_id:path}/quick-guide", tags=["Assets"])
    def save_quick_guide(
        asset_id: str,
        request: QuickGuideUpdate,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        if conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail=f"资产 {asset_id} 不存在。")
        conn.execute(
            """INSERT INTO asset_quick_guides (asset_id, instructions) VALUES (?, ?)
               ON CONFLICT(asset_id) DO UPDATE SET instructions = excluded.instructions""",
            (asset_id, request.instructions.strip()),
        )
        conn.execute("DELETE FROM asset_quick_guide_manuals WHERE asset_id = ?", (asset_id,))
        conn.executemany(
            """INSERT INTO asset_quick_guide_manuals (asset_id, position, title, url)
               VALUES (?, ?, ?, ?)""",
            [
                (asset_id, position, manual.title, manual.url)
                for position, manual in enumerate(request.manuals)
            ],
        )
        return _guide_out(conn, asset_id)

    @app.delete(
        "/api/assets/{asset_id:path}/quick-guide",
        tags=["Assets"],
        status_code=204,
    )
    def delete_quick_guide(
        asset_id: str,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> Response:
        if conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail=f"资产 {asset_id} 不存在。")
        conn.execute("DELETE FROM asset_quick_guides WHERE asset_id = ?", (asset_id,))
        return Response(status_code=204)
