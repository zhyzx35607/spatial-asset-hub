"""Maintenance order API for repair tracking and equipment history."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

from fastapi import Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

ASSET_STATUSES = {
    "normal": "正常使用",
    "observing": "观察使用",
    "unavailable": "暂不可用",
    "assessment_required": "待评估",
}
ORDER_STATUSES = {"pending": "待处理", "in_progress": "处理中", "completed": "已完成"}


class RecordRequest(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class CompleteRequest(BaseModel):
    actual_cost_cents: int = Field(ge=0)
    asset_status: Literal["normal", "observing", "unavailable", "assessment_required"]
    note: str = Field(default="", max_length=2000)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _may_handle(actor: str, role: str, assignee: str) -> bool:
    return role != "auditor" and (actor == assignee or role in {"admin", "manager"})


def _order_select() -> str:
    return """
        SELECT o.*, a.name AS asset_name, a.asset_type,
               a.condition_status AS current_asset_status
        FROM maintenance_orders o
        LEFT JOIN room_assets a ON a.asset_id = o.asset_id
    """


def _order_dict(conn: sqlite3.Connection, order_id: int, detail: bool = False) -> dict:
    row = conn.execute(_order_select() + " WHERE o.id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "维修工单不存在。")
    order = dict(row)
    order["photos"] = [
        {
            "id": int(photo["id"]),
            "file_name": str(photo["file_name"]),
            "content_type": str(photo["content_type"]),
            "url": f"/api/maintenance-orders/photos/{int(photo['id'])}",
        }
        for photo in conn.execute(
            "SELECT id, file_name, content_type FROM maintenance_order_photos WHERE order_id = ? ORDER BY id",
            (order_id,),
        )
    ]
    order["asset_status_label"] = ASSET_STATUSES.get(
        order["completed_asset_status"] or order["current_asset_status"], "未知"
    )
    if detail:
        order["records"] = [
            dict(record)
            for record in conn.execute(
                "SELECT id, actor, action, note, created_at FROM maintenance_order_records WHERE order_id = ? ORDER BY id",
                (order_id,),
            )
        ]
    return order


def _filtered_rows(
    conn: sqlite3.Connection,
    room_id: int | None,
    assignee: str | None,
    status: str | None,
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    values: list[object] = []
    if room_id is not None:
        clauses.append("o.room_id = ?")
        values.append(room_id)
    if assignee:
        clauses.append("o.assignee = ?")
        values.append(assignee)
    if status in {"pending", "in_progress", "completed"}:
        clauses.append("o.status = ?")
        values.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return conn.execute(
        _order_select() + f" {where} ORDER BY o.created_at DESC, o.id DESC", values
    ).fetchall()


def register_maintenance_order_routes(app, get_db) -> None:
    @app.get("/api/maintenance-orders", tags=["Maintenance orders"])
    def list_orders(
        room_id: int | None = None,
        assignee: str | None = None,
        status: str | None = None,
        conn=Depends(get_db),
    ) -> list[dict]:
        return [
            _order_dict(conn, int(row["id"]))
            for row in _filtered_rows(conn, room_id, assignee, status)
        ]

    @app.get("/api/maintenance-orders/{order_id}", tags=["Maintenance orders"])
    def get_order(order_id: int, conn=Depends(get_db)) -> dict:
        return _order_dict(conn, order_id, detail=True)

    @app.post(
        "/api/maintenance-orders", tags=["Maintenance orders"], status_code=201
    )
    async def create_order(
        asset_id: str = Form(min_length=1, max_length=120),
        description: str = Form(min_length=1, max_length=2000),
        discovered_at: datetime = Form(),
        assignee: str = Form(min_length=1, max_length=120),
        photo: UploadFile | None = File(default=None),
        actor: str = Header(default="admin.nebula", alias="X-Actor"),
        role: str = Header(default="admin", alias="X-Role"),
        conn=Depends(get_db),
    ) -> dict:
        if role == "auditor":
            raise HTTPException(403, "只读审计成员不能发起报修。")
        asset_id = asset_id.strip()
        assignee = assignee.strip()
        actor = actor.strip() or "admin.nebula"
        asset = conn.execute(
            """SELECT a.asset_id, a.assigned_room_id, r.room_code
               FROM room_assets a LEFT JOIN rooms r ON r.id = a.assigned_room_id
               WHERE a.asset_id = ?""",
            (asset_id,),
        ).fetchone()
        if asset is None:
            raise HTTPException(404, "设备不存在。")
        photo_data = None
        photo_type = ""
        photo_name = ""
        if photo is not None and photo.filename:
            photo_type = photo.content_type or ""
            if not photo_type.startswith("image/"):
                raise HTTPException(422, "请上传图片文件。")
            photo_data = await photo.read()
            if len(photo_data) > 8 * 1024 * 1024:
                raise HTTPException(413, "图片不能超过 8 MB。")
            photo_name = photo.filename[:255]

        conn.execute("BEGIN IMMEDIATE")
        now = _now()
        order_no = f"MO-{datetime.now(UTC):%Y%m%d}"
        cursor = conn.execute(
            """INSERT INTO maintenance_orders
               (order_no, asset_id, room_id, room_code, description, discovered_at,
                assignee, status, created_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
            (
                f"{order_no}-pending",
                asset_id,
                asset["assigned_room_id"],
                asset["room_code"] or "",
                description.strip(),
                discovered_at.isoformat(),
                assignee,
                actor,
                now,
                now,
            ),
        )
        order_id = int(cursor.lastrowid)
        order_no = f"{order_no}-{order_id:05d}"
        conn.execute(
            "UPDATE maintenance_orders SET order_no = ? WHERE id = ?",
            (order_no, order_id),
        )
        if photo_data is not None:
            conn.execute(
                """INSERT INTO maintenance_order_photos
                   (order_id, file_name, content_type, image_data) VALUES (?, ?, ?, ?)""",
                (order_id, photo_name, photo_type, photo_data),
            )
        conn.execute(
            """INSERT INTO maintenance_order_records
               (order_id, actor, action, note, created_at)
               VALUES (?, ?, '报修登记', ?, ?)""",
            (order_id, actor, description.strip(), now),
        )
        return _order_dict(conn, order_id, detail=True)

    @app.post(
        "/api/maintenance-orders/{order_id}/accept", tags=["Maintenance orders"]
    )
    def accept_order(
        order_id: int,
        actor: str = Header(default="admin.nebula", alias="X-Actor"),
        role: str = Header(default="admin", alias="X-Role"),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT status, assignee FROM maintenance_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(404, "维修工单不存在。")
        if order["status"] != "pending":
            raise HTTPException(409, "只有待处理工单可以接单。")
        actor = actor.strip()
        if actor != order["assignee"] or role == "auditor":
            raise HTTPException(403, "请由指定处理人接单。")
        now = _now()
        conn.execute(
            "UPDATE maintenance_orders SET status = 'in_progress', updated_at = ? WHERE id = ?",
            (now, order_id),
        )
        conn.execute(
            """INSERT INTO maintenance_order_records
               (order_id, actor, action, note, created_at)
               VALUES (?, ?, '接单', '', ?)""",
            (order_id, actor, now),
        )
        return _order_dict(conn, order_id, detail=True)

    @app.post(
        "/api/maintenance-orders/{order_id}/records", tags=["Maintenance orders"]
    )
    def add_record(
        order_id: int,
        request: RecordRequest,
        actor: str = Header(default="admin.nebula", alias="X-Actor"),
        role: str = Header(default="admin", alias="X-Role"),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT status, assignee FROM maintenance_orders WHERE id = ?", (order_id,)
        ).fetchone()
        if order is None:
            raise HTTPException(404, "维修工单不存在。")
        if order["status"] != "in_progress":
            raise HTTPException(409, "只有处理中工单可以补充处理记录。")
        actor = actor.strip()
        if not _may_handle(actor, role, str(order["assignee"])):
            raise HTTPException(403, "当前成员无权更新此维修工单。")
        now = _now()
        conn.execute(
            "UPDATE maintenance_orders SET updated_at = ? WHERE id = ?", (now, order_id)
        )
        conn.execute(
            """INSERT INTO maintenance_order_records
               (order_id, actor, action, note, created_at)
               VALUES (?, ?, '处理记录', ?, ?)""",
            (order_id, actor, request.note.strip(), now),
        )
        return _order_dict(conn, order_id, detail=True)

    @app.post(
        "/api/maintenance-orders/{order_id}/complete", tags=["Maintenance orders"]
    )
    def complete_order(
        order_id: int,
        request: CompleteRequest,
        actor: str = Header(default="admin.nebula", alias="X-Actor"),
        role: str = Header(default="admin", alias="X-Role"),
        conn=Depends(get_db),
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        order = conn.execute(
            "SELECT asset_id, status, assignee FROM maintenance_orders WHERE id = ?",
            (order_id,),
        ).fetchone()
        if order is None:
            raise HTTPException(404, "维修工单不存在。")
        if order["status"] != "in_progress":
            raise HTTPException(409, "只有处理中工单可以结单。")
        actor = actor.strip()
        if not _may_handle(actor, role, str(order["assignee"])):
            raise HTTPException(403, "当前成员无权完成此维修工单。")
        now = _now()
        conn.execute(
            """UPDATE maintenance_orders
               SET status = 'completed', actual_cost_cents = ?, completed_asset_status = ?,
                   updated_at = ?, completed_at = ?
               WHERE id = ?""",
            (request.actual_cost_cents, request.asset_status, now, now, order_id),
        )
        conn.execute(
            "UPDATE room_assets SET condition_status = ? WHERE asset_id = ?",
            (request.asset_status, order["asset_id"]),
        )
        note = request.note.strip()
        conn.execute(
            """INSERT INTO maintenance_order_records
               (order_id, actor, action, note, created_at)
               VALUES (?, ?, '维修完成', ?, ?)""",
            (order_id, actor, note, now),
        )
        return _order_dict(conn, order_id, detail=True)

    @app.get("/api/maintenance-orders/photos/{photo_id}", tags=["Maintenance orders"])
    def get_photo(photo_id: int, conn=Depends(get_db)) -> Response:
        photo = conn.execute(
            "SELECT file_name, content_type, image_data FROM maintenance_order_photos WHERE id = ?",
            (photo_id,),
        ).fetchone()
        if photo is None:
            raise HTTPException(404, "维修照片不存在。")
        return Response(
            bytes(photo["image_data"]),
            media_type=str(photo["content_type"]),
            headers={
                "Content-Disposition": f"inline; filename*=UTF-8''{quote(str(photo['file_name']))}"
            },
        )

    @app.get("/api/maintenance-orders.csv", tags=["Maintenance orders"])
    def export_orders(
        room_id: int | None = None,
        assignee: str | None = None,
        status: str | None = None,
        conn=Depends(get_db),
    ) -> Response:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            ["工单编号", "设备编号", "设备名称", "房间", "故障描述", "发现时间", "处理人", "状态", "实际费用(元)", "结单设备状态", "完成时间"]
        )
        for row in _filtered_rows(conn, room_id, assignee, status):
            cost = row["actual_cost_cents"]
            writer.writerow(
                [
                    row["order_no"],
                    row["asset_id"],
                    row["asset_name"] or "",
                    row["room_code"],
                    row["description"],
                    row["discovered_at"],
                    row["assignee"],
                    ORDER_STATUSES.get(str(row["status"]), str(row["status"])),
                    "" if cost is None else f"{int(cost) / 100:.2f}",
                    ASSET_STATUSES.get(row["completed_asset_status"], ""),
                    row["completed_at"] or "",
                ]
            )
        return Response(
            "\ufeff" + output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="maintenance_orders.csv"'},
        )
