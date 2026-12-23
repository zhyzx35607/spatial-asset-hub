"""Room asset catalog lookup and snapshot-based physical audit endpoints."""

import csv
import html
import io
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote, urlencode, urlsplit

from fastapi import Depends, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from .depreciation import money, straight_line_value
from spatial_asset_hub.asset_models import attach_model_previews
from spatial_asset_hub.asset_warranty.api import warranty_status


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _safe_manual_href(value: str) -> str | None:
    """Return an escaped href for quick-guide URLs accepted by the API."""
    if not value or "\\" in value or any(ord(char) < 32 for char in value):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    external = parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)
    local = (
        not parsed.scheme
        and not parsed.netloc
        and parsed.path.startswith("/")
        and not parsed.path.startswith("//")
    )
    if (not external and not local) or parsed.username or parsed.password:
        return None
    return html.escape(value, quote=True)


class CreateAuditRequest(BaseModel):
    room_id: int = Field(gt=0)


class UpdateAuditEntryRequest(BaseModel):
    status: Literal["pending", "found", "not_found"]
    observation: str = Field(default="", max_length=500)


class UnexpectedAssetRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=100)
    observation: str = Field(default="", max_length=500)


class UpdateAssetTagsRequest(BaseModel):
    tags: list[Annotated[str, Field(max_length=100)]] = Field(max_length=100)


def _normalize_asset_tags(tags: object) -> list[str]:
    if not isinstance(tags, list):
        return []
    normalized: list[str] = []
    for raw_tag in tags:
        if not isinstance(raw_tag, str):
            continue
        tag = raw_tag.strip()
        if tag and tag not in normalized:
            normalized.append(tag)
    return normalized


def _asset_dict(row: sqlite3.Row) -> dict:
    due_date = row["checkout_due_date"]
    current_holder = row["current_holder"]
    due_status = None
    if current_holder is not None and due_date:
        due_day = date.fromisoformat(str(due_date))
        today = datetime.now(UTC).date()
        if due_day < today:
            due_status = "overdue"
        elif due_day <= today + timedelta(days=7):
            due_status = "upcoming"
    latest_movement = None
    if row["latest_movement_id"] is not None:
        source_room_id = row["latest_source_room_id"]
        target_room_id = row["latest_target_room_id"]
        latest_movement = {
            "id": int(row["latest_movement_id"]),
            "moved_at": str(row["latest_moved_at"]),
            "source_room_id": int(source_room_id) if source_room_id is not None else None,
            "source_room_code": str(row["latest_source_room_code"]),
            "source_room_name": str(row["latest_source_room_name"]),
            "target_room_id": int(target_room_id) if target_room_id is not None else None,
            "target_room_code": str(row["latest_target_room_code"]),
            "target_room_name": str(row["latest_target_room_name"]),
        }
    purchase_date = row["purchase_date"]
    original_value = row["asset_original_value"]
    useful_life_years = row["useful_life_years"]
    try:
        raw_tags = json.loads(row["tags"] or "[]")
    except (TypeError, json.JSONDecodeError):
        raw_tags = []
    if purchase_date is not None and original_value is not None and useful_life_years is not None:
        accumulated_depreciation, current_value = straight_line_value(
            original_value, int(useful_life_years), str(purchase_date), date.today()
        )
        accumulated_depreciation = float(accumulated_depreciation)
        current_value = float(current_value)
    else:
        accumulated_depreciation = None
        current_value = None
    return {
        "asset_id": str(row["asset_id"]),
        "name": str(row["name"]),
        "asset_type": str(row["asset_type"]),
        "tags": _normalize_asset_tags(raw_tags),
        "serial_number": str(row["serial_number"]),
        "condition_status": str(row["condition_status"]),
        "warranty_vendor": str(row["warranty_vendor"] or ""),
        "warranty_start_date": row["warranty_start_date"],
        "warranty_expiry_date": row["warranty_expiry_date"],
        "warranty_status": warranty_status(row["warranty_expiry_date"]),
        "purchase_date": purchase_date,
        "asset_original_value": float(money(original_value)) if original_value is not None else None,
        "useful_life_years": int(useful_life_years) if useful_life_years is not None else None,
        "accumulated_depreciation": accumulated_depreciation,
        "current_value": current_value,
        "assigned_room_id": int(row["assigned_room_id"])
        if row["assigned_room_id"] is not None
        else None,
        "assigned_room_code": str(row["assigned_room_code"])
        if row["assigned_room_code"] is not None
        else None,
        "assigned_room_name": str(row["assigned_room_name"])
        if row["assigned_room_name"] is not None
        else None,
        "availability": "checked_out" if current_holder is not None else "available",
        "current_holder": str(current_holder) if current_holder is not None else None,
        "checkout_due_date": str(due_date) if due_date is not None else None,
        "due_status": due_status,
        "current_loan_id": int(row["current_loan_id"])
        if row["current_loan_id"] is not None
        else None,
        "latest_movement": latest_movement,
    }


def _asset_select() -> str:
    return """
        SELECT a.*, r.room_code AS assigned_room_code, r.room_name AS assigned_room_name,
               l.borrower AS current_holder, l.due_date AS checkout_due_date,
               l.id AS current_loan_id,
               m.id AS latest_movement_id, m.moved_at AS latest_moved_at,
               m.source_room_id AS latest_source_room_id,
               m.source_room_code AS latest_source_room_code,
               m.source_room_name AS latest_source_room_name,
               m.target_room_id AS latest_target_room_id,
               m.target_room_code AS latest_target_room_code,
               m.target_room_name AS latest_target_room_name
        FROM room_assets a
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        LEFT JOIN equipment_loans l ON l.asset_id = a.asset_id AND l.returned_at IS NULL
        LEFT JOIN asset_movements m ON m.id = (
            SELECT movement.id FROM asset_movements movement
            WHERE movement.asset_id = a.asset_id
            ORDER BY movement.moved_at DESC, movement.id DESC LIMIT 1
        )
    """


def _model_section(model: dict | None, can_manage: bool) -> str:
    if not model and not can_manage:
        return ""
    content = ""
    if model:
        filename = html.escape(model["filename"])
        file_type = html.escape(model["format"])
        if model["preview_url"]:
            image = f'<img src="{model["preview_url"]}" alt="{filename} 的三维模型预览" width="720" height="540">'
            dimensions = model["dimensions"]
            corners = model["box_corners"]
            if dimensions is not None and corners is not None:
                colors = ("#b91c1c", "#15803d", "#1d4ed8")
                edges = []
                labels = []
                for start in range(8):
                    for axis in range(3):
                        if start & (1 << axis):
                            continue
                        end = start | (1 << axis)
                        color = colors[axis] if start == 0 else "#b45309"
                        edges.append(
                            f'<line x1="{corners[start][0]:.3f}" y1="{corners[start][1]:.3f}" '
                            f'x2="{corners[end][0]:.3f}" y2="{corners[end][1]:.3f}" stroke="{color}" />'
                        )
                for axis, name in enumerate(("X", "Y", "Z")):
                    endpoint = corners[1 << axis]
                    label_x = (corners[0][0] + endpoint[0]) / 2
                    label_y = (corners[0][1] + endpoint[1]) / 2 - 8
                    labels.append(
                        f'<text x="{label_x:.3f}" y="{label_y:.3f}" fill="{colors[axis]}">{name}</text>'
                    )
                values = " · ".join(
                    f"{axis} {value:.6g}"
                    for axis, value in zip(("X", "Y", "Z"), dimensions)
                )
                longest = max(dimensions)
                ratios = " · ".join(
                    f"{axis} {value / longest:.6g}"
                    for axis, value in zip(("X", "Y", "Z"), dimensions)
                )
                content = (
                    '<input type="checkbox" id="model-bounds-toggle" checked '
                    'aria-controls="model-bounding-box">'
                    '<label for="model-bounds-toggle">显示包围盒</label>'
                    f'<div class="model-viewport">{image}'
                    '<svg id="model-bounding-box" viewBox="0 0 720 540" '
                    'role="img" aria-label="模型包围盒及 X、Y、Z 轴标记">'
                    f'{"".join(edges)}{"".join(labels)}</svg></div>'
                    f'<p id="model-dimensions">包围盒尺寸：<strong>{values}</strong></p>'
                    f'<p id="model-unit-note">{html.escape(model["unit_label"])}</p>'
                    f'<p id="model-scale-reference">比例参考（最长轴＝1）：{ratios}。'
                    '仅比较轴长比例，不代表物理场景尺度。</p>'
                )
            else:
                content = image
            description = f'{model["triangle_count"]:,} 个三角面'
        else:
            description = "暂不支持预览"
        content += (
            f'<p><strong>{filename}</strong> · {file_type} · {description}</p>'
            f'<a href="{model["download_url"]}" download>下载原文件</a>'
        )
        model_format = model["format"].casefold()
        if model_format in {"gltf", "obj"}:
            is_obj = model_format == "obj"
            dependencies_url = html.escape(
                model["download_url"].removesuffix("/download") + "/dependencies",
                quote=True,
            )
            offline_package_url = html.escape(
                model["download_url"].removesuffix("/download") + "/offline-package",
                quote=True,
            )
            dependencies_note = (
                "仅检查 .obj 引用的材质文件（MTL）和贴图是否存在；不验证图像解码、材质渲染效果或 usemtl 名称，不联网，也不修改任何文件。"
                if is_obj
                else "仅检查 .gltf 的外部缓冲文件（buffers）和贴图文件（images）是否存在，不检验文件完整性、不联网，也不修改任何文件。"
            )
            package_note = (
                "交付 ZIP 包含原始 OBJ、MTL、贴图和中文交付清单，并保留资产根目录内的相对目录；缺件、远程或不安全引用会拒绝打包，不会下载不完整的 ZIP。"
                if is_obj
                else "离线包包含原始 glTF 和本地关联文件；缺件、远程或不安全引用会拒绝打包，不会下载不完整的 ZIP。"
            )
            dependency_columns = (
                '<th scope="col">来源</th><th scope="col">原始引用</th>'
                if is_obj
                else ""
            )
            dependency_reason_column = '<th scope="col">说明</th>' if is_obj else ""
            repair_note = (
                "预期本地位置相对于所选资产根目录；来源包含文件名和行号，请补齐文件或修正引用后重新检查。"
                if is_obj
                else "预期本地位置相对于模型关联文件根目录；请在该位置补齐文件后重新检查。"
            )
            content += f'''<div id="model-dependencies">
<p id="model-dependencies-note">{dependencies_note}</p>
<div class="actions"><button id="model-dependencies-check" type="button" data-url="{dependencies_url}" data-format="{model_format}" aria-describedby="model-dependencies-note">{"检查材质与贴图" if is_obj else "检查关联文件"}</button></div>
<p id="model-dependencies-status" role="status" aria-live="polite"></p>
<div class="actions"><button id="model-offline-package" type="button" data-url="{offline_package_url}" data-dependencies-url="{dependencies_url}" aria-describedby="model-offline-package-note">{"下载交付ZIP" if is_obj else "下载离线包"}</button></div>
<p id="model-offline-package-note">{package_note}</p>
<p id="model-offline-package-status" role="status" aria-live="polite"></p>
<div id="model-offline-package-errors" hidden>
<p id="model-offline-package-error-summary"></p>
<div id="model-offline-package-unsupported" hidden><h3>不支持打包的引用</h3><ul id="model-offline-package-unsupported-list"></ul></div>
</div>
<div id="model-dependencies-results" hidden>
<div class="model-dependencies-table-wrapper"><table id="model-dependencies-table">
<caption>关联文件检查结果</caption>
<thead><tr>{dependency_columns}<th scope="col">相对路径</th><th scope="col">类别</th><th scope="col">检查状态</th>{dependency_reason_column}</tr></thead>
<tbody id="model-dependencies-rows"></tbody></table></div>
<h3>缺件列表</h3><p id="model-dependencies-missing-summary"></p>
<ul id="model-dependencies-missing-list"></ul>
<div id="model-dependencies-repair-results" hidden>
<p id="model-dependencies-repair-note">{repair_note}</p>
<div class="model-dependencies-table-wrapper"><table id="model-dependencies-repair-table" aria-describedby="model-dependencies-repair-note">
<caption>缺件修复清单</caption>
<thead><tr><th scope="col">{"来源" if is_obj else "模型"}</th><th scope="col">原始引用</th><th scope="col">预期本地位置</th></tr></thead>
<tbody id="model-dependencies-repair-rows"></tbody></table></div>
</div>
<button id="model-dependencies-copy" type="button" class="secondary" disabled>复制中文缺件清单</button>
<p id="model-dependencies-copy-status" role="status" aria-live="polite"></p>
<label id="model-dependencies-copy-label" for="model-dependencies-copy-text" hidden>请手动复制中文缺件清单</label>
<textarea id="model-dependencies-copy-text" rows="6" readonly hidden></textarea>
</div></div>'''
    if can_manage:
        content += f"""<form id="asset-model-form">
<p id="model-help">OBJ、STL 可预览并查看尺寸，其他格式仅保存原文件。尺寸包含已写入顶点的变换，文件未声明物理单位时使用模型单位。单个文件不超过 10 MiB，文件名和缩略图随清单公开。</p>
<div class="actions"><input type="file" name="file" aria-label="选择模型文件" aria-describedby="model-help" required>
<button type="submit">{'替换模型' if model else '导入模型'}</button></div>
<p role="status"></p></form>"""
    return f'<section id="asset-model-preview" aria-label="三维模型"><h2>三维模型</h2>{content}</section>'


def _get_audit(conn: sqlite3.Connection, audit_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT a.*, r.room_code, r.room_name
        FROM room_audits a JOIN rooms r ON r.id = a.room_id
        WHERE a.id = ?
        """,
        (audit_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Room audit {audit_id} not found.")
    return row


def _counts(conn: sqlite3.Connection, audit_id: int, room_id: int) -> dict[str, int]:
    rows = conn.execute(
        "SELECT expected_room_id, status FROM room_audit_entries WHERE audit_id = ?",
        (audit_id,),
    ).fetchall()
    expected = [row for row in rows if row["expected_room_id"] == room_id and row["status"] != "unexpected"]
    return {
        "expected": len(expected),
        "found": sum(row["status"] == "found" for row in expected),
        "not_found": sum(row["status"] == "not_found" for row in expected),
        "pending": sum(row["status"] == "pending" for row in expected),
        "unexpected": sum(row["status"] == "unexpected" for row in rows),
    }


def _audit_detail(conn: sqlite3.Connection, audit_id: int) -> dict:
    audit = _get_audit(conn, audit_id)
    entries = conn.execute(
        """
        SELECT e.*, a.asset_id AS catalog_asset_id, a.name AS catalog_name,
               a.asset_type AS catalog_asset_type, a.serial_number AS catalog_serial_number,
               a.assigned_room_id, r.room_code AS assigned_room_code,
               r.room_name AS assigned_room_name
        FROM room_audit_entries e
        LEFT JOIN room_assets a ON a.asset_id = e.asset_id
        LEFT JOIN rooms r ON r.id = a.assigned_room_id
        WHERE e.audit_id = ? ORDER BY e.id ASC
        """,
        (audit_id,),
    ).fetchall()
    result_entries = []
    for entry in entries:
        # Catalog rows remain linked for opening current details; snapshot values keep the
        # audit readable even if a catalog record is removed in a future workflow.
        asset = {
            "asset_id": str(entry["asset_id"]),
            "name": str(entry["catalog_name"] or entry["asset_name"]),
            "asset_type": str(entry["catalog_asset_type"] or entry["asset_type"]),
            "serial_number": str(entry["catalog_serial_number"] or entry["serial_number"]),
            "assigned_room_id": int(entry["assigned_room_id"])
            if entry["assigned_room_id"] is not None
            else None,
            "assigned_room_code": str(entry["assigned_room_code"])
            if entry["assigned_room_code"] is not None
            else None,
            "assigned_room_name": str(entry["assigned_room_name"])
            if entry["assigned_room_name"] is not None
            else None,
        }
        result_entries.append(
            {
                "id": int(entry["id"]),
                "asset_id": str(entry["asset_id"]),
                "expected_room_id": int(entry["expected_room_id"])
                if entry["expected_room_id"] is not None
                else None,
                "status": str(entry["status"]),
                "observation": str(entry["observation"]),
                "asset": asset,
                "asset_url": f"/api/assets/{entry['asset_id']}",
            }
        )
    return {
        "id": int(audit["id"]),
        "room_id": int(audit["room_id"]),
        "room_code": str(audit["room_code"]),
        "room_name": str(audit["room_name"]),
        "status": str(audit["status"]),
        "created_at": str(audit["created_at"]),
        "updated_at": str(audit["updated_at"]),
        "completed_at": audit["completed_at"],
        "counts": _counts(conn, audit_id, int(audit["room_id"])),
        "entries": result_entries,
    }


def _audit_summary(conn: sqlite3.Connection, audit: sqlite3.Row) -> dict:
    return {
        "id": int(audit["id"]),
        "room_id": int(audit["room_id"]),
        "room_code": str(audit["room_code"]),
        "room_name": str(audit["room_name"]),
        "status": str(audit["status"]),
        "created_at": str(audit["created_at"]),
        "updated_at": str(audit["updated_at"]),
        "completed_at": audit["completed_at"],
        "counts": _counts(conn, int(audit["id"]), int(audit["room_id"])),
    }


def register_room_audit_routes(app, get_db, auth) -> None:
    DbConn = Annotated[sqlite3.Connection, Depends(get_db)]

    @app.get("/api/assets", tags=["Assets"])
    def list_assets(
        conn: DbConn,
        q: Annotated[str, Query(max_length=120)] = "",
        asset_id: Annotated[str | None, Query(alias="id", max_length=100)] = None,
        room_id: Annotated[int | None, Query(gt=0)] = None,
        asset_type: Annotated[str | None, Query(max_length=100)] = None,
        tag: Annotated[str | None, Query(max_length=100)] = None,
        warranty_filter: Annotated[
            Literal["none", "active", "upcoming", "expired"] | None,
            Query(alias="warranty_status"),
        ] = None,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if asset_id:
            clauses.append("a.asset_id = ?")
            params.append(asset_id.strip())
        if q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(a.asset_id LIKE ? OR a.name LIKE ? OR a.asset_type LIKE ? OR a.serial_number LIKE ?)")
            params.extend([like] * 4)
        if room_id is not None:
            clauses.append("a.assigned_room_id = ?")
            params.append(room_id)
        if asset_type and asset_type.strip():
            clauses.append("a.asset_type = ?")
            params.append(asset_type.strip())
        if tag and tag.strip():
            clauses.append(
                """EXISTS (
                    SELECT 1 FROM json_each(
                        CASE WHEN json_valid(a.tags) THEN a.tags ELSE '[]' END
                    ) AS asset_tag
                    WHERE json_type(
                        CASE WHEN json_valid(a.tags) THEN a.tags ELSE '[]' END
                    ) = 'array'
                      AND asset_tag.type = 'text' AND asset_tag.value = ?
                )"""
            )
            params.append(tag.strip())
        today = datetime.now(UTC).date()
        if warranty_filter == "none":
            clauses.append("(a.warranty_expiry_date IS NULL OR a.warranty_expiry_date = '')")
        elif warranty_filter == "expired":
            clauses.append("a.warranty_expiry_date < ?")
            params.append(today.isoformat())
        elif warranty_filter == "upcoming":
            clauses.append("a.warranty_expiry_date BETWEEN ? AND ?")
            params.extend([today.isoformat(), (today + timedelta(days=30)).isoformat()])
        elif warranty_filter == "active":
            clauses.append("a.warranty_expiry_date > ?")
            params.append((today + timedelta(days=30)).isoformat())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(_asset_select() + f" {where} ORDER BY a.asset_id LIMIT 500", params).fetchall()
        assets = [_asset_dict(row) for row in rows]
        attach_model_previews(conn, assets)
        return assets

    @app.patch("/api/assets/{asset_id:path}/tags", tags=["Assets"])
    def update_asset_tags(
        asset_id: str,
        request: UpdateAssetTagsRequest,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        if not conn.execute(
            "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone():
            raise HTTPException(404, f"Asset {asset_id} not found.")
        tags = _normalize_asset_tags(request.tags)
        conn.execute(
            "UPDATE room_assets SET tags = ? WHERE asset_id = ?",
            (json.dumps(tags, ensure_ascii=False), asset_id),
        )
        return {"tags": tags}

    @app.get("/api/assets/{asset_id:path}", tags=["Assets"])
    def get_asset(
        asset_id: str,
        conn: DbConn,
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict:
        row = conn.execute(_asset_select() + " WHERE a.asset_id = ?", (asset_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Asset {asset_id} not found.")
        asset = _asset_dict(row)
        attach_model_previews(conn, [asset])
        return asset

    @app.get("/assets/{asset_id:path}", tags=["Assets"], response_class=HTMLResponse)
    def asset_detail_page(
        asset_id: str,
        conn: DbConn,
        inventory_id: int | None = None,
        saved: str | None = None,
        _principal=Depends(
            auth.require_roles("admin", "manager", "requester", "auditor", login_redirect=True)
        ),
    ) -> HTMLResponse:
        row = conn.execute(_asset_select() + " WHERE a.asset_id = ?", (asset_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Asset {asset_id} not found.")
        asset = _asset_dict(row)
        attach_model_previews(conn, [asset])
        model_section = _model_section(asset["model_preview"], _principal.role in {"admin", "manager"})
        values = {key: html.escape(str(value or "")) for key, value in asset.items()}
        values["purchase_date"] = html.escape(str(asset["purchase_date"] or "—"))
        values["useful_life_years"] = (
            f"{asset['useful_life_years']} 年" if asset["useful_life_years"] is not None else "—"
        )
        for field in ("asset_original_value", "accumulated_depreciation", "current_value"):
            amount = asset[field]
            values[field] = f"{amount:,.2f}" if amount is not None else "—"
        warranty_label = {
            "none": "未登记",
            "active": "正常",
            "upcoming": "即将到期",
            "expired": "已过期",
        }.get(str(asset["warranty_status"]), "未知")
        can_submit_repair = _principal.role in {"admin", "manager", "requester"}
        can_manage_tags = _principal.role in {"admin", "manager"}
        raw_asset_tags = asset.get("tags") or []
        if isinstance(raw_asset_tags, str):
            raw_asset_tags = [raw_asset_tags]
        asset_tags = []
        for raw_tag in raw_asset_tags:
            tag = str(raw_tag or "").strip()
            if tag and tag not in asset_tags:
                asset_tags.append(tag)
        loan_columns = {
            str(column["name"])
            for column in conn.execute("PRAGMA table_info(equipment_loans)").fetchall()
        }
        handled_by_column = "handled_by" if "handled_by" in loan_columns else "''"
        return_handled_by_column = (
            "return_handled_by" if "return_handled_by" in loan_columns else "''"
        )
        loan_history = conn.execute(
            f"""
            SELECT id, borrower, {handled_by_column} AS handled_by,
                   checked_out_at, due_date, handoff_note, returned_at,
                   return_note, {return_handled_by_column} AS return_handled_by
            FROM equipment_loans
            WHERE asset_id = ?
            ORDER BY id DESC
            LIMIT 20
            """,
            (asset_id,),
        ).fetchall()
        current_loan = next(
            (
                loan
                for loan in loan_history
                if loan["returned_at"] is None
                and int(loan["id"]) == asset["current_loan_id"]
            ),
            None,
        )
        location = " · ".join(filter(None, (asset["assigned_room_code"], asset["assigned_room_name"])))
        values["location"] = html.escape(location or "未分配")
        condition_labels = {
            "normal": "正常使用",
            "observing": "观察使用",
            "unavailable": "暂不可用",
            "assessment_required": "待评估",
        }
        values["condition_status"] = condition_labels.get(
            str(asset.get("condition_status", "normal")), "未知"
        )
        maintenance_orders = conn.execute(
            "SELECT * FROM maintenance_orders WHERE asset_id = ? ORDER BY id DESC",
            (asset_id,),
        ).fetchall()
        maintenance_schedules = conn.execute(
            "SELECT * FROM maintenance_schedules WHERE asset_id = ? ORDER BY due_date DESC, id DESC",
            (asset_id,),
        ).fetchall()
        schedule_status_labels = {"scheduled": "待保养", "completed": "已完成"}
        schedule_cards = []
        for schedule in maintenance_schedules:
            schedule_id = int(schedule["id"])
            schedule_status = str(schedule["status"])
            interval_days = int(schedule["interval_days"] or 30)
            last_maintained_on = schedule["last_maintained_on"]
            maintenance_note = str(schedule["maintenance_note"] or "")
            schedule_fields = (
                f"<dt>计划日期</dt><dd>{html.escape(str(schedule['due_date']))}</dd>"
                f"<dt>保养事项</dt><dd>{html.escape(str(schedule['task']))}</dd>"
                f"<dt>负责人</dt><dd>{html.escape(str(schedule['assignee']))}</dd>"
                f"<dt>保养周期</dt><dd>{interval_days} 天</dd>"
                f"<dt>上次维护日期</dt><dd>{html.escape(str(last_maintained_on or '—'))}</dd>"
                f"<dt>维护说明</dt><dd>{html.escape(maintenance_note or '—')}</dd>"
                f"<dt>状态</dt><dd>{schedule_status_labels.get(schedule_status, '未知')}</dd>"
            )
            actions = ""
            if can_submit_repair and schedule_status == "scheduled":
                actions = f"""<form class="maintenance-schedule-edit" data-schedule-id="{schedule_id}">
<label>计划日期<input name="due_date" type="date" value="{html.escape(str(schedule['due_date']), quote=True)}" required></label>
<label>保养事项<input name="task" maxlength="200" value="{html.escape(str(schedule['task']), quote=True)}" required></label>
<label>负责人<input name="assignee" maxlength="120" value="{html.escape(str(schedule['assignee']), quote=True)}" required></label>
<label>保养周期（天）<input name="interval_days" type="number" min="1" value="{interval_days}" required></label>
<label>上次维护日期（可选）<input name="last_maintained_on" type="date" value="{html.escape(str(last_maintained_on or ''), quote=True)}"></label>
<label>维护说明<textarea name="maintenance_note" rows="3" maxlength="2000">{html.escape(maintenance_note)}</textarea></label>
<button type="submit" class="secondary">保存修改</button><p class="maintenance-schedule-result" role="status" aria-live="polite"></p>
</form>
<form class="maintenance-schedule-complete" data-schedule-id="{schedule_id}" data-due-date="{html.escape(str(schedule['due_date']), quote=True)}">
<p>完成后系统会按保养周期自动生成下一次计划；填写下一次日期可改为手动安排。</p>
<label>完成说明<textarea name="completion_note" rows="3" maxlength="2000" placeholder="记录本次维护内容或发现的问题"></textarea></label>
<label>下一次日期（可选）<input name="next_due_date" type="date"></label>
<label>下一次事项<input name="next_task" maxlength="200" placeholder="沿用本次事项"></label>
<label>下一次负责人<input name="next_assignee" maxlength="120" placeholder="沿用本次负责人"></label>
<button type="submit">标记保养完成</button><p class="maintenance-schedule-result" role="status" aria-live="polite"></p>
</form>"""
            completed_details = ""
            if schedule_status == "completed":
                completed_details = (
                    f"<p>完成时间 {html.escape(str(schedule['completed_at'] or '—'))}"
                    f" · 经办人 {html.escape(str(schedule['completed_by'] or '—'))}</p>"
                    f"<p>完成说明：{html.escape(str(schedule['completion_note'] or '—'))}</p>"
                )
            schedule_cards.append(
                f'<article class="maintenance-schedule-card" data-schedule-id="{schedule_id}">'
                f"<dl>{schedule_fields}</dl>{completed_details}{actions}</article>"
            )
        maintenance_schedule_history = "".join(schedule_cards) or '<p>暂无保养安排。</p>'
        maintenance_schedule_form = (
            f"""<form id="maintenance-schedule-create" data-asset-id="{values['asset_id']}">
<label for="maintenance-due-date">下次保养日期</label><input id="maintenance-due-date" name="due_date" type="date" required>
<label for="maintenance-task">保养事项</label><input id="maintenance-task" name="task" maxlength="200" required placeholder="例如：清洁滤网并检查运行状态">
<label for="maintenance-assignee">负责人</label><input id="maintenance-assignee" name="assignee" maxlength="120" value="{html.escape(_principal.username, quote=True)}" required>
<label for="maintenance-interval-days">保养周期（天）</label><input id="maintenance-interval-days" name="interval_days" type="number" min="1" value="30" required>
<label for="maintenance-last-maintained-on">上次维护日期（可选）</label><input id="maintenance-last-maintained-on" name="last_maintained_on" type="date">
<label for="maintenance-note">维护说明</label><textarea id="maintenance-note" name="maintenance_note" rows="3" maxlength="2000" placeholder="填写日常维护要求或注意事项"></textarea>
<button type="submit">新增保养安排</button><p id="maintenance-schedule-create-result" role="status" aria-live="polite"></p>
</form>"""
            if can_submit_repair
            else '<p>当前身份仅可查看保养安排。</p>'
        )
        repair_status_labels = {
            "pending": "待处理",
            "in_progress": "处理中",
            "completed": "已完成",
        }
        repair_cards = []
        for order in maintenance_orders:
            photos = conn.execute(
                "SELECT id, file_name FROM maintenance_order_photos WHERE order_id = ? ORDER BY id",
                (order["id"],),
            ).fetchall()
            photo_links = " ".join(
                f'<a href="/api/maintenance-orders/photos/{int(photo["id"])}" target="_blank" rel="noopener">{html.escape(str(photo["file_name"]))}</a>'
                for photo in photos
            )
            records = conn.execute(
                "SELECT actor, action, note, created_at FROM maintenance_order_records WHERE order_id = ? ORDER BY id",
                (order["id"],),
            ).fetchall()
            record_list = "".join(
                f"<li><strong>{html.escape(str(record['action']))}</strong> · {html.escape(str(record['actor']))} · {html.escape(str(record['created_at']))}<br>{html.escape(str(record['note']))}</li>"
                for record in records
            )
            cost = (
                "—"
                if order["actual_cost_cents"] is None
                else f"¥{int(order['actual_cost_cents']) / 100:.2f}"
            )
            completed_status = condition_labels.get(
                str(order["completed_asset_status"] or ""), "—"
            )
            repair_cards.append(
                f"""<article class="repair-record">
<h3>{html.escape(str(order['order_no']))} · {repair_status_labels.get(str(order['status']), '未知')}</h3>
<p>{html.escape(str(order['description']))}</p>
<p>发现于 {html.escape(str(order['discovered_at']))} · 处理人 {html.escape(str(order['assignee']))}</p>
<p>实际费用 {cost} · 结单设备状态 {completed_status}</p>
<ul>{record_list}</ul><p>{photo_links}</p></article>"""
            )
        repair_history = "".join(repair_cards) or '<p>暂无维修记录。</p>'
        repair_submit_link = (
            '<a class="maintenance-link" href="#repair-request-form">提交报修</a>'
            if can_submit_repair
            else ""
        )
        latest_movement = asset["latest_movement"]
        if latest_movement:
            source_location = " · ".join(
                part
                for part in (
                    latest_movement["source_room_code"],
                    latest_movement["source_room_name"],
                )
                if part
            )
            target_location = " · ".join(
                part
                for part in (
                    latest_movement["target_room_code"],
                    latest_movement["target_room_name"],
                )
                if part
            )
            movement_history = f"""<section class="movement-history">
<h2>最近位置变更</h2>
<dl class="movement-details">
<dt>搬迁时间</dt><dd>{html.escape(latest_movement['moved_at'])}</dd>
<dt>原房间</dt><dd>{html.escape(source_location or '—')}</dd>
<dt>目标房间</dt><dd>{html.escape(target_location or '—')}</dd>
</dl></section>"""
        else:
            movement_history = (
                '<section class="movement-history"><h2>最近位置变更</h2>'
                "<p>暂无搬迁记录。</p></section>"
            )
        repair_submission_form = (
            f"""<section class="repair-request">
<h2>提交报修</h2>
<form id="repair-request-form" data-asset-id="{values['asset_id']}">
<label for="repair-description">故障描述</label>
<textarea id="repair-description" name="description" maxlength="2000" required placeholder="请描述设备故障、发生时间或异常现象"></textarea>
<div class="actions"><button type="submit">提交报修</button></div>
<p id="repair-request-result" role="status" aria-live="polite"></p>
</form>
</section>"""
            if can_submit_repair
            else ""
        )
        maintenance_url = f"/?maintenance_asset_id={quote(asset_id, safe='')}"
        maintenance_calendar_url = f"/?maintenance_calendar_asset_id={quote(asset_id, safe='')}"
        print_label_url = html.escape(f"/?{urlencode({'print_asset': asset['asset_id']})}", quote=True)
        if asset["current_holder"]:
            if asset["due_status"] == "overdue":
                values["availability"] = "逾期"
            elif asset["due_status"] == "upcoming":
                values["availability"] = "即将到期"
            else:
                values["availability"] = "借出中"
            values["checkout"] = (
                f"<dt>当前借用人</dt><dd>{values['current_holder']}</dd>"
                f"<dt>借出经办人</dt><dd>{html.escape(str(current_loan['handled_by'] or '—')) if current_loan else '—'}</dd>"
                f"<dt>应归还日期</dt><dd>{values['checkout_due_date']}</dd>"
                f"<dt>借出备注</dt><dd>{html.escape(str(current_loan['handoff_note'] or '—')) if current_loan else '—'}</dd>"
                f"<dt>借用记录</dt><dd><a href=\"/api/equipment-checkout/loans/{values['current_loan_id']}/receipt.html\">查看借用记录</a></dd>"
            )
        else:
            values["availability"] = "可借用"
            values["checkout"] = ""
        if loan_history:
            history_records = []
            for loan in loan_history:
                returned_at = loan["returned_at"]
                history_records.append(
                    f"""<article class="loan-record">
<h3>{'当前借用' if returned_at is None else '借用记录'}</h3>
<dl class="loan-details">
<dt>借用人</dt><dd>{html.escape(str(loan['borrower'] or '—'))}</dd>
<dt>借出经办人</dt><dd>{html.escape(str(loan['handled_by'] or '—'))}</dd>
<dt>借出时间</dt><dd>{html.escape(str(loan['checked_out_at'] or '—'))}</dd>
<dt>预计归还日</dt><dd>{html.escape(str(loan['due_date'] or '—'))}</dd>
<dt>实际归还时间</dt><dd>{html.escape(str(returned_at or '未归还'))}</dd>
<dt>归还经办人</dt><dd>{html.escape(str(loan['return_handled_by'] or '—'))}</dd>
<dt>借出备注</dt><dd>{html.escape(str(loan['handoff_note'] or '—'))}</dd>
<dt>归还备注</dt><dd>{html.escape(str(loan['return_note'] or '—'))}</dd>
</dl></article>"""
                )
            loan_history_html = (
                '<section class="loan-history"><h2>借还记录</h2>'
                + "".join(history_records)
                + "</section>"
            )
        else:
            loan_history_html = (
                '<section class="loan-history"><h2>借还记录</h2>'
                '<p>暂无借还记录。</p></section>'
            )
        checkout_actions = ""
        if _principal.role in {"admin", "manager", "requester"}:
            today = datetime.now(UTC).date()
            handler = html.escape(_principal.username, quote=True)
            if current_loan is None:
                default_due_date = (today + timedelta(days=7)).isoformat()
                checkout_actions = f"""<section class="equipment-checkout-actions">
<h2>登记借用</h2>
<form id="equipment-checkout-form" data-asset-id="{values['asset_id']}">
<label for="checkout-borrower">借用人</label><input id="checkout-borrower" name="borrower" maxlength="120" required>
<label for="checkout-handler">借出经办人</label><input id="checkout-handler" name="handled_by" value="{handler}" maxlength="120" required>
<label for="checkout-due-date">预计归还日期</label><input id="checkout-due-date" name="due_date" type="date" min="{today.isoformat()}" value="{default_due_date}" required>
<label for="checkout-note">借出备注</label><textarea id="checkout-note" name="handoff_note" maxlength="1000"></textarea>
<div class="actions"><button type="submit">确认借出</button></div>
<p id="equipment-checkout-result" role="status" aria-live="polite"></p>
</form>
</section>"""
            else:
                checkout_actions = f"""<section class="equipment-checkout-actions">
<h2>登记归还</h2>
<form id="equipment-return-form" data-loan-id="{int(current_loan['id'])}">
<label for="return-handler">归还经办人</label><input id="return-handler" name="handled_by" value="{handler}" maxlength="120" required>
<label for="return-note">归还备注</label><textarea id="return-note" name="return_note" maxlength="1000"></textarea>
<div class="actions"><button type="submit">确认归还</button></div>
<p id="equipment-return-result" role="status" aria-live="polite"></p>
</form>
</section>"""
        room_options = conn.execute(
            "SELECT id, room_code, room_name FROM rooms ORDER BY room_code"
        ).fetchall()
        observed_options = ['<option value="">仅记录为已找到时可留空</option>'] + [
            f'<option value="{int(room["id"])}">{html.escape(str(room["room_code"]))} · {html.escape(str(room["room_name"]))}</option>'
            for room in room_options
        ]
        active_inventories = conn.execute(
            """
            SELECT i.id, i.scope_type, r.room_code, r.room_name,
                   f.floor_label, b.code AS building_code
            FROM room_inventories i
            LEFT JOIN rooms r ON r.id = i.room_id
            LEFT JOIN floors f ON f.id = COALESCE(i.floor_id, r.floor_id)
            LEFT JOIN buildings b ON b.id = f.building_id
            WHERE i.status = 'in_progress'
            ORDER BY i.updated_at DESC, i.id DESC
            """
        ).fetchall()
        options = []
        for active in active_inventories:
            label = (
                f"{active['room_code']} · {active['room_name']}"
                if active["scope_type"] == "room"
                else " · ".join(
                    str(part)
                    for part in (active["building_code"], active["floor_label"])
                    if part
                )
            )
            selected = " selected" if inventory_id == int(active["id"]) else ""
            options.append(
                f'<option value="{int(active["id"])}"{selected}>{html.escape(label)}</option>'
            )
        saved_message = {
            "found": "资产已记录为“已找到”。",
            "location_mismatch": "资产已记录为“位置不符”。",
        }.get(saved or "", "")
        inventory_action = (
            f"""<section class="inventory">
<h2>加入当前盘点</h2>
<form method="post" action="/room-inventories/from-label">
<input type="hidden" name="asset_id" value="{values['asset_id']}">
<label for="inventory">选择进行中的盘点</label>
<select id="inventory" name="inventory_id">{''.join(options)}</select>
<label for="observed-room">实际所在房间（位置不符时必填）</label>
<select id="observed-room" name="observed_room_id">{''.join(observed_options)}</select>
<div class="actions"><button type="submit" name="status" value="found">记录为已找到</button>
<button type="submit" name="status" value="location_mismatch" class="secondary">记录为位置不符</button></div>
<p id="inventory-result" role="status">{saved_message}</p>
</form>
</section>"""
            if active_inventories
            else '<section class="inventory"><h2>加入当前盘点</h2><p>当前没有进行中的盘点，请先从空间详情创建盘点。</p></section>'
        )
        guide_row = conn.execute(
            "SELECT instructions FROM asset_quick_guides WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
        guide_instructions = str(guide_row["instructions"] or "").strip() if guide_row else ""
        guide_manual_rows = conn.execute(
            """SELECT title, url FROM asset_quick_guide_manuals
               WHERE asset_id = ? ORDER BY position ASC""",
            (asset_id,),
        ).fetchall()
        manual_items = []
        for manual in guide_manual_rows:
            href = _safe_manual_href(str(manual["url"]))
            if href is not None:
                title = html.escape(str(manual["title"]))
                manual_items.append(
                    f'<li><a href="{href}" target="_blank" rel="noopener noreferrer">{title}</a></li>'
                )
        guide_content = []
        if guide_instructions:
            guide_content.append(
                f'<p class="quick-guide-instructions">{html.escape(guide_instructions)}</p>'
            )
        if manual_items:
            guide_content.append(f'<ul class="quick-guide-manuals">{"".join(manual_items)}</ul>')
        if not guide_content:
            guide_content.append('<p class="quick-guide-empty">暂无设备使用说明。</p>')
        quick_guide_section = (
            '<section class="quick-guide" aria-labelledby="quick-guide-title">'
            '<h2 id="quick-guide-title">设备使用说明</h2>'
            + "".join(guide_content)
            + "</section>"
        )
        tag_items = []
        for tag in asset_tags:
            controls = ""
            if can_manage_tags:
                escaped_tag = html.escape(tag, quote=True)
                controls = (
                    f'<button type="button" class="asset-tag-edit secondary" '
                    f'data-tag="{escaped_tag}">编辑</button>'
                    f'<button type="button" class="asset-tag-delete secondary" '
                    f'data-tag="{escaped_tag}">删除</button>'
                )
            tag_items.append(
                f'<li class="asset-tag-item" data-tag="{html.escape(tag, quote=True)}">'
                f'<span class="asset-tag-label">{html.escape(tag)}</span>{controls}</li>'
            )
        asset_tags_section = (
            f'''<section id="asset-tags" class="asset-tags" data-asset-id="{values['asset_id']}" aria-labelledby="asset-tags-title">
<h2 id="asset-tags-title">资产标签</h2>
<ul id="asset-tag-list" class="asset-tag-list">{''.join(tag_items)}</ul>
<p id="asset-tags-empty" class="asset-tags-empty"{' hidden' if asset_tags else ''}>暂无标签。</p>'''
            + (
                '''<form id="asset-tags-form" class="asset-tags-form">
<label for="asset-tag-input">添加或修改标签</label>
<div class="asset-tags-controls"><input id="asset-tag-input" name="tag" maxlength="100" autocomplete="off" placeholder="例如：需校准">
<button type="submit" id="asset-tag-submit">添加标签</button>
<button type="button" id="asset-tag-cancel" class="secondary" hidden>取消编辑</button></div>
<p id="asset-tags-status" role="status" aria-live="polite"></p>
</form>'''
                if can_manage_tags
                else '<p class="asset-tags-readonly">当前身份仅可查看标签。</p>'
            )
            + "</section>"
        )
        page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>资产详情 · {values['asset_id']}</title><link rel="icon" href="data:,">
<style>
body {{ margin: 0; padding: 24px 16px; color: #172033; background: #f8fafc; font: 16px/1.5 system-ui, sans-serif; }}
main {{ max-width: 620px; margin: 0 auto; padding: 22px; border: 1px solid #dbe3ee; border-radius: 12px; background: #fff; }}
p {{ margin: 5px 0 0; color: #64748b; }}
dl {{ display: grid; grid-template-columns: 9rem 1fr; gap: 12px; margin: 24px 0 0; }}
dt {{ color: #64748b; }}
dd {{ margin: 0; overflow-wrap: anywhere; font-weight: 600; }}
a {{ color: #1d4ed8; }}
label {{ display: block; margin: 12px 0 6px; }}
select, button {{ min-height: 42px; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
select {{ width: 100%; background: white; }}
button {{ color: white; border-color: #1d4ed8; background: #1d4ed8; cursor: pointer; }}
button.secondary {{ color: #172033; border-color: #cbd5e1; background: white; }}
.inventory {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.inventory h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.movement-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.movement-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.movement-details {{ margin: 12px 0 0; grid-template-columns: 8rem 1fr; gap: 8px 12px; }}
.loan-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.loan-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.equipment-checkout-actions {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.equipment-checkout-actions h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.equipment-checkout-actions input, .equipment-checkout-actions textarea {{ width: 100%; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.equipment-checkout-actions textarea {{ min-height: 80px; }}
.equipment-checkout-actions p {{ min-height: 1.5em; margin-top: 8px; }}
.maintenance-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.maintenance-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.maintenance-schedule {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.maintenance-schedule h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.maintenance-schedule input, .maintenance-schedule textarea {{ width: 100%; box-sizing: border-box; padding: 9px 10px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.maintenance-schedule p[role="status"] {{ min-height: 1.5em; margin-top: 8px; }}
.maintenance-schedule-card {{ margin-top: 12px; padding: 14px; border: 1px solid #dbe3ee; border-radius: 10px; }}
.maintenance-schedule-card dl {{ margin: 0; grid-template-columns: 7rem 1fr; gap: 8px 12px; }}
.maintenance-schedule-card form {{ margin-top: 14px; padding-top: 10px; border-top: 1px solid #e2e8f0; }}
.maintenance-schedule-card label {{ margin: 8px 0 4px; }}
.maintenance-schedule-complete > p:first-child {{ margin-top: 0; }}
.repair-request, .repair-request-history {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.repair-request h2, .repair-request-history h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.repair-request textarea {{ width: 100%; min-height: 110px; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.repair-request-record {{ margin-top: 12px; padding: 14px; border: 1px solid #dbe3ee; border-radius: 10px; }}
.repair-request-record h3 {{ margin: 0; font-size: 1rem; }}
.repair-request-record p {{ margin-top: 8px; }}
.repair-request-record .unfinished {{ color: #9a3412; font-weight: 600; }}
.loan-record {{ padding: 14px 0; border-top: 1px solid #e2e8f0; }}
.loan-record h3 {{ margin: 0; font-size: 1rem; }}
.loan-details {{ margin: 12px 0 0; grid-template-columns: 8rem 1fr; gap: 8px 12px; }}
.actions {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
#asset-model-preview {{ padding: 16px; border: 1px solid #dbe3ee; border-radius: 10px; overflow-wrap: anywhere; }}
#asset-model-preview h2 {{ margin: 0 0 8px; font-size: 1.15rem; }}
#asset-model-preview img {{ display: block; width: 100%; height: auto; border-radius: 8px; }}
.model-viewport {{ position: relative; margin-top: 10px; }}
#model-bounding-box {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
#model-bounding-box line {{ stroke-width: 2; vector-effect: non-scaling-stroke; }}
#model-bounding-box text {{ font-size: 18px; font-weight: 700; text-anchor: middle; paint-order: stroke; stroke: white; stroke-width: 4px; stroke-linejoin: round; }}
#model-bounds-toggle:not(:checked) ~ .model-viewport #model-bounding-box {{ display: none; }}
#model-unit-note, #model-scale-reference {{ color: #475569; font-size: 0.875rem; }}
#asset-model-form .actions {{ align-items: center; justify-content: space-between; }}
#asset-model-form input {{ max-width: 100%; }}
#model-help {{ font-size: 0.875rem; }}
#model-dependencies {{ margin-top: 16px; padding-top: 12px; border-top: 1px solid #e2e8f0; }}
#model-dependencies [hidden] {{ display: none; }}
#model-dependencies-note {{ font-size: 0.875rem; }}
.model-dependencies-table-wrapper {{ overflow-x: auto; }}
#model-dependencies-table {{ width: 100%; margin-top: 12px; border-collapse: collapse; font-size: 0.875rem; }}
#model-dependencies-table caption {{ text-align: left; font-weight: 600; }}
#model-dependencies-table th, #model-dependencies-table td {{ padding: 8px; border-bottom: 1px solid #e2e8f0; text-align: left; vertical-align: top; }}
#model-dependencies h3 {{ margin: 16px 0 0; font-size: 1rem; }}
#model-dependencies-copy-text {{ width: 100%; box-sizing: border-box; padding: 10px; font: inherit; }}
#model-dependencies button:disabled {{ opacity: 0.65; cursor: wait; }}
#inventory-result {{ min-height: 1.5em; margin-top: 8px; }}
.print-label {{ display: inline-block; margin-top: 24px; margin-right: 12px; padding: 10px 14px; border-radius: 8px; color: #fff; background: #1d4ed8; text-decoration: none; font-weight: 600; }}
.repair-record {{ margin-top: 12px; padding: 14px; border: 1px solid #dbe3ee; border-radius: 10px; }}
.repair-record h3 {{ margin: 0; font-size: 1rem; }}
.repair-record ul {{ padding-left: 20px; }}
.repair-record li {{ margin-top: 8px; }}
.maintenance-link {{ display: inline-block; margin-top: 24px; margin-right: 12px; padding: 10px 14px; border-radius: 8px; color: #fff; background: #0f766e; text-decoration: none; font-weight: 600; }}
.quick-guide {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.quick-guide h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.quick-guide-instructions {{ color: #334155; white-space: pre-wrap; overflow-wrap: anywhere; }}
.quick-guide-empty {{ color: #64748b; }}
.quick-guide-manuals {{ margin: 10px 0 0; padding-left: 22px; }}
.quick-guide-manuals li {{ margin-top: 6px; overflow-wrap: anywhere; }}
.asset-tags {{ margin-top: 26px; padding-top: 8px; border-top: 1px solid #e2e8f0; }}
.asset-tags h2 {{ margin-bottom: 8px; font-size: 1.15rem; }}
.asset-tag-list {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }}
.asset-tag-item {{ display: inline-flex; align-items: center; gap: 6px; max-width: 100%; padding: 6px 8px 6px 12px; border: 1px solid #bfdbfe; border-radius: 999px; color: #1e3a8a; background: #eff6ff; overflow-wrap: anywhere; }}
.asset-tag-label {{ overflow-wrap: anywhere; }}
.asset-tag-item button {{ min-height: 30px; padding: 3px 8px; font-size: .875rem; }}
.asset-tags-empty, .asset-tags-readonly {{ color: #64748b; }}
.asset-tags-empty[hidden] {{ display: none; }}
.asset-tags-form {{ margin-top: 14px; }}
.asset-tags-controls {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
.asset-tags-controls input {{ flex: 1 1 14rem; min-height: 42px; box-sizing: border-box; padding: 8px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font: inherit; }}
.asset-tags-form p[role="status"] {{ min-height: 1.5em; margin-top: 8px; }}
</style></head><body><main>
<a href="/">空间资产中枢</a><p>设备台账详情</p>
<h1>{values['name']}</h1>
{model_section}
<dl><dt>资产编号</dt><dd>{values['asset_id']}</dd>
<dt>类型</dt><dd>{values['asset_type']}</dd>
<dt>序列号</dt><dd>{values['serial_number'] or '—'}</dd>
<dt>当前归属</dt><dd>{values['location']}</dd>
<dt>设备状态</dt><dd>{values['condition_status']}</dd>
<dt>保修厂商</dt><dd>{values['warranty_vendor'] or '—'}</dd>
<dt>保修开始日期</dt><dd>{values['warranty_start_date'] or '—'}</dd>
<dt>保修到期日期</dt><dd>{values['warranty_expiry_date'] or '—'}</dd>
<dt>保修状态</dt><dd>{warranty_label}</dd>
<dt>购置日期</dt><dd>{values['purchase_date']}</dd>
<dt>资产原值</dt><dd>{values['asset_original_value']} 元</dd>
<dt>使用年限</dt><dd>{values['useful_life_years']}</dd>
<dt>累计折旧</dt><dd>{values['accumulated_depreciation']} 元</dd>
<dt>当前估值</dt><dd>{values['current_value']} 元</dd>
<dt>借用状态</dt><dd>{values['availability']}</dd>{values['checkout']}</dl>
{asset_tags_section}
{quick_guide_section}
<a class="print-label" href="{print_label_url}">打印二维码标签</a>
{repair_submit_link}
<a href="{maintenance_url}">打开维修看板</a>
<a href="/?equipment_asset_id={quote(asset['asset_id'], safe='')}">管理设备借还</a>
<a href="/?reservation_asset_id={quote(asset['asset_id'], safe='')}">查看预约日程</a>
<a class="maintenance-link" href="{html.escape(maintenance_calendar_url, quote=True)}">打开保养到期清单</a>
{movement_history}
{checkout_actions}
{loan_history_html}
{repair_submission_form}
<section id="repair-request-history" class="repair-request-history" data-asset-id="{values['asset_id']}" aria-live="polite">
<h2>报修进度与历史记录</h2>
<p id="repair-request-loading">正在加载报修记录……</p>
<div id="repair-request-list"></div>
</section>
<section class="maintenance-history"><h2>维修记录</h2>{repair_history}</section>
<section class="maintenance-schedule" id="maintenance-schedule-section" data-asset-id="{values['asset_id']}">
<h2>设备保养安排</h2><p>计划保养独立于故障报修；请维护保养周期、上次维护日期和维护说明。完成后系统会按周期自动生成下一次计划，并保留完成记录。</p>
{maintenance_schedule_form}
<div id="maintenance-schedule-list" aria-live="polite">{maintenance_schedule_history}</div>
</section>
{inventory_action}
</main><script>
(() => {{
  const form = document.getElementById("repair-request-form");
  const assetId = document.getElementById("repair-request-history").dataset.assetId;
  const loading = document.getElementById("repair-request-loading");
  const recordList = document.getElementById("repair-request-list");
  const statusLabels = {{ pending: "待处理", in_progress: "处理中", completed: "已完成" }};
  const checkoutForm = document.getElementById("equipment-checkout-form");
  const returnForm = document.getElementById("equipment-return-form");
  const maintenanceCreateForm = document.getElementById("maintenance-schedule-create");
  const modelForm = document.getElementById("asset-model-form");
  const modelDependenciesCheck = document.getElementById("model-dependencies-check");
  const modelOfflinePackage = document.getElementById("model-offline-package");
  const assetTagsSection = document.getElementById("asset-tags");
  const assetTagList = document.getElementById("asset-tag-list");
  const assetTagsEmpty = document.getElementById("asset-tags-empty");
  const assetTagsForm = document.getElementById("asset-tags-form");
  const assetTagInput = document.getElementById("asset-tag-input");
  const assetTagSubmit = document.getElementById("asset-tag-submit");
  const assetTagCancel = document.getElementById("asset-tag-cancel");
  const assetTagsStatus = document.getElementById("asset-tags-status");
  const normalizeTags = (values) => {{
    const normalized = [];
    if (!Array.isArray(values)) return normalized;
    for (const rawValue of values) {{
      const tag = String(rawValue ?? "").trim();
      if (tag && !normalized.includes(tag)) normalized.push(tag);
    }}
    return normalized;
  }};
  let tags = normalizeTags(
    assetTagList
      ? Array.from(assetTagList.querySelectorAll("[data-tag]"), (element) => element.dataset.tag)
      : [],
  );
  let editingTag = null;
  let tagsBusy = false;

  function setTagsBusy(busy) {{
    tagsBusy = busy;
    if (assetTagsForm) {{
      assetTagInput.disabled = busy;
      assetTagSubmit.disabled = busy;
      assetTagCancel.disabled = busy;
    }}
    assetTagList?.querySelectorAll("button").forEach((button) => {{
      button.disabled = busy;
    }});
  }}

  function renderTags() {{
    if (!assetTagList) return;
    assetTagList.replaceChildren();
    for (const tag of tags) {{
      const item = document.createElement("li");
      item.className = "asset-tag-item";
      item.dataset.tag = tag;
      const label = document.createElement("span");
      label.className = "asset-tag-label";
      label.textContent = tag;
      item.appendChild(label);
      if (assetTagsForm) {{
        const editButton = document.createElement("button");
        editButton.type = "button";
        editButton.className = "asset-tag-edit secondary";
        editButton.textContent = "编辑";
        editButton.addEventListener("click", () => {{
          if (tagsBusy) return;
          editingTag = tag;
          assetTagInput.value = tag;
          assetTagSubmit.textContent = "保存标签";
          assetTagCancel.hidden = false;
          assetTagsStatus.textContent = "正在编辑标签。";
          assetTagInput.focus();
        }});
        item.appendChild(editButton);
        const deleteButton = document.createElement("button");
        deleteButton.type = "button";
        deleteButton.className = "asset-tag-delete secondary";
        deleteButton.textContent = "删除";
        deleteButton.addEventListener("click", async () => {{
          if (tagsBusy) return;
          const saved = await persistTags(tags.filter((currentTag) => currentTag !== tag));
          if (saved && editingTag === tag) resetTagEditor();
        }});
        item.appendChild(deleteButton);
      }}
      assetTagList.appendChild(item);
    }}
    if (assetTagsEmpty) assetTagsEmpty.hidden = tags.length > 0;
    setTagsBusy(tagsBusy);
  }}

  function resetTagEditor() {{
    editingTag = null;
    if (!assetTagsForm) return;
    assetTagInput.value = "";
    assetTagSubmit.textContent = "添加标签";
    assetTagCancel.hidden = true;
  }}

  async function persistTags(nextTags) {{
    if (!assetTagsForm) return false;
    const normalizedTags = normalizeTags(nextTags);
    setTagsBusy(true);
    assetTagsStatus.textContent = "正在保存标签…";
    try {{
      const response = await fetch(`/api/assets/${{encodeURIComponent(assetId)}}/tags`, {{
        method: "PATCH",
        credentials: "same-origin",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ tags: normalizedTags }}),
      }});
      const body = await response.json().catch(() => null);
      if (!response.ok) {{
        const detail = typeof body?.detail === "string" ? body.detail : body?.detail?.message;
        throw new Error(detail || "保存标签失败，请稍后重试。");
      }}
      tags = normalizeTags(Array.isArray(body?.tags) ? body.tags : normalizedTags);
      renderTags();
      assetTagsStatus.textContent = "标签已保存。";
      return true;
    }} catch (error) {{
      assetTagsStatus.textContent = error.message || "保存标签失败，请稍后重试。";
      return false;
    }} finally {{
      setTagsBusy(false);
    }}
  }}

  assetTagsForm?.addEventListener("submit", async (event) => {{
    event.preventDefault();
    const nextTag = assetTagInput.value.trim();
    if (!nextTag) {{
      assetTagsStatus.textContent = "请输入标签。";
      assetTagInput.focus();
      return;
    }}
    if (tags.some((tag) => tag === nextTag && tag !== editingTag)) {{
      assetTagsStatus.textContent = "该标签已存在。";
      assetTagInput.focus();
      return;
    }}
    const nextTags = tags.slice();
    const editingIndex = editingTag === null ? -1 : nextTags.indexOf(editingTag);
    if (editingIndex >= 0) nextTags[editingIndex] = nextTag;
    else nextTags.push(nextTag);
    const saved = await persistTags(nextTags);
    if (saved) resetTagEditor();
  }});

  assetTagCancel?.addEventListener("click", () => {{
    if (tagsBusy) return;
    resetTagEditor();
    assetTagsStatus.textContent = "";
  }});
  if (assetTagsSection) renderTags();
  modelForm?.addEventListener("submit", async (event) => {{
    event.preventDefault();
    const button = modelForm.querySelector("button");
    const status = modelForm.querySelector('[role="status"]');
    button.disabled = true;
    status.textContent = "正在导入模型…";
    try {{
      const response = await fetch(`/api/assets/${{encodeURIComponent(assetId)}}/model`, {{
        method: "PUT", body: new FormData(modelForm),
      }});
      if (!response.ok) {{
        const error = await response.json();
        status.textContent = typeof error.detail === "string" ? error.detail : "请选择有效的模型文件。";
        return;
      }}
      window.location.reload();
    }} catch {{
      status.textContent = "模型导入失败，请检查连接后重试。";
    }} finally {{
      button.disabled = false;
    }}
  }});

  if (modelDependenciesCheck) {{
    const dependenciesStatus = document.getElementById("model-dependencies-status");
    const dependenciesResults = document.getElementById("model-dependencies-results");
    const dependenciesTable = document.getElementById("model-dependencies-table");
    const dependenciesRows = document.getElementById("model-dependencies-rows");
    const missingSummary = document.getElementById("model-dependencies-missing-summary");
    const missingList = document.getElementById("model-dependencies-missing-list");
    const repairResults = document.getElementById("model-dependencies-repair-results");
    const repairRows = document.getElementById("model-dependencies-repair-rows");
    const copyButton = document.getElementById("model-dependencies-copy");
    const copyStatus = document.getElementById("model-dependencies-copy-status");
    const copyLabel = document.getElementById("model-dependencies-copy-label");
    const copyText = document.getElementById("model-dependencies-copy-text");
    const packageStatus = document.getElementById("model-offline-package-status");
    const packageErrors = document.getElementById("model-offline-package-errors");
    const packageErrorSummary = document.getElementById("model-offline-package-error-summary");
    const packageUnsupported = document.getElementById("model-offline-package-unsupported");
    const packageUnsupportedList = document.getElementById("model-offline-package-unsupported-list");
    const isObj = modelDependenciesCheck.dataset.format === "obj";
    const packageName = isObj ? "交付 ZIP" : "离线包";
    const dependencyKindLabels = {{ buffer: "缓冲", image: "贴图", material: "材质", texture: "贴图" }};
    const dependencyStatusLabels = {{
      present: "存在", missing: "缺失", embedded: "无需外部文件",
      remote: "远程链接未检查", blocked: isObj ? "已阻止" : "超出允许目录未检查",
    }};
    const dependencySource = (dependency) => Number.isInteger(dependency.line)
      ? `${{dependency.source || "—"}}:${{dependency.line}}` : dependency.source || "—";
    const isDependencyReport = (body) => body && Array.isArray(body.dependencies)
      && Array.isArray(body.missing_files)
      && (isObj
        ? typeof body.ready === "boolean" && typeof body.repair_text === "string"
          && Array.isArray(body.repair_items) && Array.isArray(body.unpackaged_files)
        : typeof body.missing_text === "string");
    let missingText = "";

    const resetDependencyResults = () => {{
      copyButton.disabled = true;
      dependenciesResults.hidden = true;
      dependenciesTable.hidden = false;
      dependenciesRows.replaceChildren();
      missingList.replaceChildren();
      repairRows.replaceChildren();
      repairResults.hidden = true;
      missingSummary.textContent = "";
      missingText = "";
      copyStatus.textContent = "";
      copyText.value = "";
      copyText.hidden = true;
      copyLabel.hidden = true;
      dependenciesStatus.textContent = "";
    }};
    const renderMissingFiles = (paths, summary, text, repairItems = []) => {{
      missingList.replaceChildren();
      for (const path of paths) addText(missingList, "li", path);
      repairRows.replaceChildren();
      for (const item of repairItems) {{
        const row = document.createElement("tr");
        addText(row, "td", item.model);
        addText(row, "td", item.uri);
        addText(row, "td", item.expected_path);
        repairRows.appendChild(row);
      }}
      repairResults.hidden = repairItems.length === 0;
      missingSummary.textContent = summary;
      missingText = text;
      copyButton.disabled = false;
      dependenciesResults.hidden = false;
    }};
    const renderDependencies = (body) => {{
      dependenciesRows.replaceChildren();
      dependenciesTable.hidden = false;
      for (const dependency of body.dependencies) {{
        const row = document.createElement("tr");
        if (isObj) {{
          addText(row, "td", dependencySource(dependency));
          addText(row, "td", dependency.reference || "—");
        }}
        addText(row, "td", dependency.path || "—");
        addText(row, "td", dependencyKindLabels[dependency.kind] || "关联文件");
        addText(row, "td", dependencyStatusLabels[dependency.status] || "未检查");
        if (isObj) addText(row, "td", dependency.reason || "—");
        dependenciesRows.appendChild(row);
      }}
      const uncheckedCount = body.dependencies.filter((dependency) =>
        !["present", "missing", "embedded"].includes(dependency.status)).length;
      const summary = body.missing_files.length
        ? "缺失以下外部文件："
        : uncheckedCount ? "已检查的本地外部文件未发现缺失；未检查项不代表文件存在。"
        : "未发现缺失的外部文件。";
      renderMissingFiles(body.missing_files, summary,
        typeof body.repair_text === "string" ? body.repair_text : body.missing_text,
        Array.isArray(body.repair_items) ? body.repair_items : []);
      return uncheckedCount;
    }};
    const renderPackageRejection = (message, missing, unpackaged, inspection = {{}}) => {{
      packageErrorSummary.textContent = `${{packageName}}未生成：${{message}}`;
      if (isObj && isDependencyReport(inspection)) renderDependencies(inspection);
      if (missing.length || (isObj && Array.isArray(inspection.repair_items) && inspection.repair_items.length)) {{
        dependenciesTable.hidden = !isObj || !Array.isArray(inspection.dependencies);
        missingList.replaceChildren();
        renderMissingFiles(missing, missing.length
          ? `${{packageName}}缺失以下外部文件，未生成 ZIP：` : "以下引用无法交付，请查看修复清单：",
          typeof inspection.repair_text === "string" ? inspection.repair_text
            : typeof inspection.missing_text === "string" ? inspection.missing_text
            : ["缺失文件：", ...missing].join("\\n"),
          Array.isArray(inspection.repair_items) ? inspection.repair_items : []);
      }}
      packageUnsupportedList.replaceChildren();
      for (const reference of unpackaged) {{
        addText(packageUnsupportedList, "li", isObj
          ? `${{dependencySource(reference)}} → ${{reference.reference || reference.path || "—"}} → ${{reference.path || "—"}}：${{reference.reason || "该引用无法交付。"}}`
          : `${{reference.path}}：${{reference.reason}}`);
      }}
      packageUnsupported.hidden = unpackaged.length === 0;
      packageErrors.hidden = false;
      packageStatus.textContent = "未下载任何 ZIP 文件，请查看原因和引用清单。";
    }};

    modelDependenciesCheck.addEventListener("click", async () => {{
      if (modelDependenciesCheck.disabled) return;
      modelDependenciesCheck.disabled = true;
      modelOfflinePackage.disabled = true;
      resetDependencyResults();
      packageErrors.hidden = true;
      packageStatus.textContent = "";
      dependenciesStatus.textContent = "正在检查关联文件…";
      try {{
        const response = await fetch(modelDependenciesCheck.dataset.url, {{
          credentials: "same-origin", cache: "no-store",
        }});
        const body = await response.json().catch(() => null);
        if (!response.ok) {{
          if (response.status === 401) {{
            dependenciesStatus.textContent = "登录已失效，请重新登录后再检查。";
          }} else if (response.status === 403) {{
            dependenciesStatus.textContent = "当前账号无权检查关联文件，请联系管理员。";
          }} else if (response.status === 404) {{
            dependenciesStatus.textContent = "模型文件不存在，请刷新页面后重试。";
          }} else if (response.status === 422) {{
            dependenciesStatus.textContent = isObj
              ? "无法检查此模型，请确认文件是有效的 .obj 文件。"
              : "无法检查此模型，请确认文件是有效的 .gltf 文件。";
          }} else if (response.status === 503) {{
            dependenciesStatus.textContent = "关联文件检查服务暂不可用，请稍后重试。";
          }} else {{
            dependenciesStatus.textContent = "关联文件检查失败，请稍后重试。";
          }}
          return;
        }}
        if (!isDependencyReport(body)) {{
          dependenciesStatus.textContent = "检查结果无效，请稍后重试。";
          return;
        }}
        const uncheckedCount = renderDependencies(body);
        dependenciesStatus.textContent = `检查完成：共 ${{body.dependencies.length}} 项关联文件，缺失 ${{body.missing_files.length}} 项，未检查 ${{uncheckedCount}} 项。`
          + (uncheckedCount ? "未检查项不代表文件存在。" : "");
        if (isObj) dependenciesStatus.textContent += body.ready
          ? "可下载交付ZIP。" : "暂不可交付，请补齐文件或修正引用后重新检查。";
      }} catch {{
        dependenciesStatus.textContent = "关联文件检查失败，请检查网络连接后重试。";
      }} finally {{
        modelDependenciesCheck.disabled = false;
        modelOfflinePackage.disabled = false;
      }}
    }});

    copyButton.addEventListener("click", async () => {{
      if (copyButton.disabled) return;
      copyButton.disabled = true;
      modelDependenciesCheck.disabled = true;
      modelOfflinePackage.disabled = true;
      copyStatus.textContent = "";
      copyText.hidden = true;
      copyLabel.hidden = true;
      try {{
        if (!navigator.clipboard?.writeText) throw new Error("无法自动复制。");
        await navigator.clipboard.writeText(missingText);
        copyStatus.textContent = "中文缺件清单已复制。";
      }} catch {{
        copyText.value = missingText;
        copyText.hidden = false;
        copyLabel.hidden = false;
        copyText.focus();
        copyText.select();
        copyStatus.textContent = "无法自动复制，请在下方文本框中手动复制。";
      }} finally {{
        copyButton.disabled = false;
        modelDependenciesCheck.disabled = false;
        modelOfflinePackage.disabled = false;
      }}
    }});

    modelOfflinePackage.addEventListener("click", async () => {{
      if (modelOfflinePackage.disabled) return;
      modelOfflinePackage.disabled = true;
      modelDependenciesCheck.disabled = true;
      resetDependencyResults();
      packageStatus.textContent = "正在检查关联文件…";
      packageErrors.hidden = true;
      packageErrorSummary.textContent = "";
      packageUnsupportedList.replaceChildren();
      packageUnsupported.hidden = true;
      try {{
        const preflightResponse = await fetch(modelOfflinePackage.dataset.dependenciesUrl, {{
          credentials: "same-origin", cache: "no-store",
        }});
        const preflight = await preflightResponse.json().catch(() => null);
        if (!preflightResponse.ok) {{
          const detail = preflight?.detail;
          const message = typeof detail === "string" ? detail : detail?.message;
          renderPackageRejection(message || `无法检查关联文件，未生成${{packageName}}。`, [], []);
          return;
        }}
        if (!isDependencyReport(preflight)
            || preflight.dependencies.some((dependency) => !dependency || typeof dependency.path !== "string"
              || !["present", "missing", "embedded", "remote", "blocked"].includes(dependency.status)
              || (isObj && dependency.status === "embedded"))) {{
          renderPackageRejection(`检查结果无效，未生成${{packageName}}。`, [], []);
          return;
        }}
        const unsupported = (isObj ? preflight.unpackaged_files : preflight.dependencies)
          .filter((dependency) => dependency.status === "remote" || dependency.status === "blocked")
          .map((dependency) => ({{
            ...dependency,
            reason: dependency.reason || (dependency.status === "remote" ? "远程文件不会被打包。" : "不安全路径已阻止。"),
          }}));
        renderDependencies(preflight);
        if (preflight.missing_files.length || unsupported.length
            || (isObj && (!preflight.ready || preflight.unpackaged_files.length))) {{
          const reasons = [];
          if (preflight.missing_files.length) reasons.push("存在缺失文件");
          if (unsupported.length) reasons.push("存在远程或不安全引用");
          if (!reasons.length) reasons.push("引用未通过交付检查");
          renderPackageRejection(`已检查关联文件，${{reasons.join("且")}}。`, preflight.missing_files, unsupported, preflight);
          return;
        }}
        packageStatus.textContent = `文件齐全，正在生成${{packageName}}…`;
        const response = await fetch(modelOfflinePackage.dataset.url, {{
          credentials: "same-origin", cache: "no-store",
        }});
        if (!response.ok) {{
          const body = await response.json().catch(() => null);
          const detail = body?.detail;
          const missing = detail?.missing_files ?? [];
          const unpackaged = detail?.unpackaged_files ?? [];
          const message = typeof detail === "string" ? detail : detail?.message;
          renderPackageRejection(message || `服务端拒绝生成${{packageName}}，请稍后重试。`, missing, unpackaged, detail ?? {{}});
          return;
        }}
        if (!response.headers.get("content-type")?.toLowerCase().includes("application/zip")) {{
          packageStatus.textContent = "服务器返回的内容不是 ZIP 文件，未开始下载。";
          return;
        }}
        const objectUrl = URL.createObjectURL(await response.blob());
        const downloadLink = document.createElement("a");
        downloadLink.href = objectUrl;
        downloadLink.download = isObj ? "模型交付包.zip" : "模型离线包.zip";
        document.body.appendChild(downloadLink);
        downloadLink.click();
        downloadLink.remove();
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
        packageStatus.textContent = `${{packageName}}已生成，下载已开始。`;
      }} catch {{
        packageStatus.textContent = `${{packageName}}下载失败，请检查网络连接后重试。`;
      }} finally {{
        modelOfflinePackage.disabled = false;
        modelDependenciesCheck.disabled = false;
      }}
    }});
  }}

  async function submitMaintenanceForm(form, url, method, result, payload) {{
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    result.textContent = "正在保存…";
    try {{
      const response = await fetch(url, {{
        method,
        credentials: "same-origin",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload),
      }});
      if (!response.ok) {{
        const body = await response.json().catch(() => null);
        const detail = typeof body?.detail === "string" ? body.detail : body?.detail?.message;
        throw new Error(detail || "保存保养安排失败，请检查填写内容后重试。");
      }}
      result.textContent = "已保存，正在更新保养安排…";
      window.location.reload();
    }} catch (error) {{
      result.textContent = error.message || "保存失败，请稍后重试。";
      button.disabled = false;
    }}
  }}

  if (maintenanceCreateForm) {{
    const dueDate = maintenanceCreateForm.elements.namedItem("due_date");
    const today = new Date().toISOString().slice(0, 10);
    dueDate.min = today;
    if (!dueDate.value) {{
      const defaultDate = new Date();
      defaultDate.setDate(defaultDate.getDate() + 30);
      dueDate.value = defaultDate.toISOString().slice(0, 10);
    }}
    maintenanceCreateForm.addEventListener("submit", (event) => {{
      event.preventDefault();
      const assetId = maintenanceCreateForm.dataset.assetId;
      const result = document.getElementById("maintenance-schedule-create-result");
      const data = Object.fromEntries(new FormData(maintenanceCreateForm).entries());
      void submitMaintenanceForm(maintenanceCreateForm, "/api/maintenance-calendar", "POST", result, {{
        asset_id: assetId,
        due_date: data.due_date,
        task: data.task,
        assignee: data.assignee,
        interval_days: Number(data.interval_days || 30),
        last_maintained_on: data.last_maintained_on || null,
        maintenance_note: data.maintenance_note || "",
      }});
    }});
  }}

  document.querySelectorAll(".maintenance-schedule-edit").forEach((form) => {{
    form.addEventListener("submit", (event) => {{
      event.preventDefault();
      const result = form.querySelector(".maintenance-schedule-result") || document.createElement("p");
      const scheduleId = form.dataset.scheduleId;
      const data = Object.fromEntries(new FormData(form).entries());
      void submitMaintenanceForm(form, `/api/maintenance-calendar/${{scheduleId}}`, "PUT", result, {{
        due_date: data.due_date,
        task: data.task,
        assignee: data.assignee,
        interval_days: Number(data.interval_days || 30),
        last_maintained_on: data.last_maintained_on || null,
        maintenance_note: data.maintenance_note || "",
      }});
    }});
  }});

  document.querySelectorAll(".maintenance-schedule-complete").forEach((form) => {{
    const today = new Date().toISOString().slice(0, 10);
    const [year, month, day] = form.dataset.dueDate.split("-").map(Number);
    const afterCurrentPlan = new Date(Date.UTC(year, month - 1, day + 1)).toISOString().slice(0, 10);
    form.elements.namedItem("next_due_date").min = afterCurrentPlan > today ? afterCurrentPlan : today;
    form.addEventListener("submit", (event) => {{
      event.preventDefault();
      const result = form.querySelector(".maintenance-schedule-result");
      const scheduleId = form.dataset.scheduleId;
      const data = Object.fromEntries(new FormData(form).entries());
      const payload = {{ completion_note: data.completion_note || "" }};
      if (data.next_due_date) {{
        payload.next_schedule = {{
          due_date: data.next_due_date,
          task: data.next_task || form.closest(".maintenance-schedule-card").querySelector("dd:nth-of-type(2)").textContent,
          assignee: data.next_assignee || form.closest(".maintenance-schedule-card").querySelector("dd:nth-of-type(3)").textContent,
        }};
      }}
      void submitMaintenanceForm(form, `/api/maintenance-calendar/${{scheduleId}}/complete`, "POST", result, payload);
    }});
  }});

  async function submitLoanAction(form, url, result) {{
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    result.textContent = "正在保存…";
    try {{
      const response = await fetch(url, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(Object.fromEntries(new FormData(form).entries())),
      }});
      if (!response.ok) {{
        const body = await response.json().catch(() => null);
        const detail = typeof body?.detail === "string" ? body.detail : body?.detail?.message;
        throw new Error(detail || "登记失败，请稍后重试。");
      }}
      result.textContent = "登记成功，正在更新资产状态和借还记录…";
      window.location.reload();
    }} catch (error) {{
      result.textContent = error.message || "登记失败，请稍后重试。";
      button.disabled = false;
    }}
  }}

  checkoutForm?.addEventListener("submit", (event) => {{
    event.preventDefault();
    const assetId = checkoutForm.dataset.assetId;
    const result = document.getElementById("equipment-checkout-result");
    void submitLoanAction(
      checkoutForm,
      `/api/equipment-checkout/assets/${{encodeURIComponent(assetId)}}/checkout`,
      result,
    );
  }});

  returnForm?.addEventListener("submit", (event) => {{
    event.preventDefault();
    const loanId = returnForm.dataset.loanId;
    const result = document.getElementById("equipment-return-result");
    void submitLoanAction(
      returnForm,
      `/api/equipment-checkout/loans/${{encodeURIComponent(loanId)}}/return`,
      result,
    );
  }});

  function addText(parent, tagName, text, className) {{
    const element = document.createElement(tagName);
    element.textContent = text;
    if (className) element.className = className;
    parent.appendChild(element);
    return element;
  }}

  function renderRequests(requests) {{
    recordList.replaceChildren();
    if (requests.length === 0) {{
      addText(recordList, "p", "暂无报修记录。");
      return;
    }}

    for (const request of requests) {{
      const article = document.createElement("article");
      article.className = "repair-request-record";
      const status = statusLabels[request.status] || "未知状态";
      addText(article, "h3", `报修 #${{request.id}} · ${{status}}`);
      if (request.status !== "completed") {{
        addText(article, "p", "此报修尚未完成。", "unfinished");
      }}
      addText(article, "p", `提交人 ${{request.submitted_by || "—"}} · ${{request.submitted_at || ""}}`);
      addText(article, "p", request.description || "");
      if (request.handler_note) addText(article, "p", `处理说明：${{request.handler_note}}`);

      if (request.records && request.records.length) {{
        const records = document.createElement("ul");
        for (const record of request.records) {{
          const recordStatus = statusLabels[record.status] || record.status || "";
          const entry = document.createElement("li");
          entry.textContent = [record.action, recordStatus, record.actor, record.created_at, record.note]
            .filter(Boolean).join(" · ");
          records.appendChild(entry);
        }}
        article.appendChild(records);
      }}
      recordList.appendChild(article);
    }}
  }}

  async function loadRequests() {{
    loading.textContent = "正在加载报修记录……";
    try {{
      const response = await fetch(`/api/assets/${{encodeURIComponent(assetId)}}/repair-requests`, {{
        credentials: "same-origin"
      }});
      if (!response.ok) throw new Error("加载报修记录失败，请刷新页面重试。");
      renderRequests(await response.json());
      loading.textContent = "";
    }} catch (error) {{
      loading.textContent = error.message || "加载报修记录失败，请刷新页面重试。";
    }}
  }}

  if (form) {{
    const description = document.getElementById("repair-description");
    const result = document.getElementById("repair-request-result");
    form.addEventListener("submit", async (event) => {{
      event.preventDefault();
      const button = form.querySelector("button[type=submit]");
      button.disabled = true;
      result.textContent = "正在提交……";
      try {{
        const response = await fetch("/api/repair-requests", {{
          method: "POST",
          credentials: "same-origin",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ asset_id: assetId, description: description.value.trim() }})
        }});
        if (!response.ok) {{
          const payload = await response.json().catch(() => ({{}}));
          throw new Error(payload.detail || "提交失败，请检查描述后重试。");
        }}
        description.value = "";
        result.textContent = "报修已提交，处理进度会显示在下方。";
        await loadRequests();
      }} catch (error) {{
        result.textContent = error.message || "提交失败，请稍后重试。";
      }} finally {{
        button.disabled = false;
      }}
    }});
  }}

  loadRequests();
}})();
</script></body></html>"""
        return HTMLResponse(page)

    @app.post("/api/room-audits", tags=["Room audits"])
    def create_room_audit(
        request: CreateAuditRequest,
        response: Response,
        conn: DbConn,
    ) -> dict:
        conn.execute("BEGIN IMMEDIATE")
        room = conn.execute("SELECT id FROM rooms WHERE id = ?", (request.room_id,)).fetchone()
        if room is None:
            raise HTTPException(404, f"Room {request.room_id} not found.")
        active = conn.execute(
            "SELECT id FROM room_audits WHERE room_id = ? AND status = 'in_progress'",
            (request.room_id,),
        ).fetchone()
        if active is not None:
            return _audit_detail(conn, int(active["id"]))

        now = _now()
        cursor = conn.execute(
            "INSERT INTO room_audits (room_id, status, created_at, updated_at) VALUES (?, 'in_progress', ?, ?)",
            (request.room_id, now, now),
        )
        audit_id = int(cursor.lastrowid)
        expected = conn.execute(
            "SELECT * FROM room_assets WHERE assigned_room_id = ? ORDER BY asset_id",
            (request.room_id,),
        ).fetchall()
        conn.executemany(
            """
            INSERT INTO room_audit_entries
                (audit_id, asset_id, expected_room_id, asset_name, asset_type, serial_number)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (audit_id, row["asset_id"], request.room_id, row["name"], row["asset_type"], row["serial_number"])
                for row in expected
            ],
        )
        response.status_code = 201
        return _audit_detail(conn, audit_id)

    @app.get("/api/room-audits", tags=["Room audits"])
    def list_room_audits(
        conn: DbConn,
        status: Annotated[Literal["all", "in_progress", "completed"], Query()] = "all",
    ) -> list[dict]:
        sql = """
            SELECT a.*, r.room_code, r.room_name FROM room_audits a
            JOIN rooms r ON r.id = a.room_id
        """
        if status == "all":
            rows = conn.execute(sql + " ORDER BY a.updated_at DESC, a.id DESC").fetchall()
        else:
            rows = conn.execute(
                sql + " WHERE a.status = ? ORDER BY a.updated_at DESC, a.id DESC", (status,)
            ).fetchall()
        return [_audit_summary(conn, row) for row in rows]

    @app.get("/api/room-audits/{audit_id}", tags=["Room audits"])
    def get_room_audit(audit_id: int, conn: DbConn) -> dict:
        return _audit_detail(conn, audit_id)

    @app.patch("/api/room-audits/{audit_id}/entries/{entry_id}", tags=["Room audits"])
    def update_room_audit_entry(
        audit_id: int,
        entry_id: int,
        request: UpdateAuditEntryRequest,
        conn: DbConn,
    ) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] != "in_progress":
            raise HTTPException(409, "A completed audit cannot be changed.")
        entry = conn.execute(
            "SELECT id, status FROM room_audit_entries WHERE id = ? AND audit_id = ?",
            (entry_id, audit_id),
        ).fetchone()
        if entry is None:
            raise HTTPException(404, f"Audit entry {entry_id} not found.")
        if entry["status"] == "unexpected":
            raise HTTPException(409, "Unexpected records can only be added through asset lookup.")
        conn.execute(
            "UPDATE room_audit_entries SET status = ?, observation = ? WHERE id = ?",
            (request.status, request.observation.strip(), entry_id),
        )
        conn.execute("UPDATE room_audits SET updated_at = ? WHERE id = ?", (_now(), audit_id))
        return _audit_detail(conn, audit_id)

    @app.post("/api/room-audits/{audit_id}/unexpected", tags=["Room audits"])
    def add_unexpected_asset(
        audit_id: int,
        request: UnexpectedAssetRequest,
        conn: DbConn,
    ) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] != "in_progress":
            raise HTTPException(409, "A completed audit cannot be changed.")
        asset_id = request.asset_id.strip()
        asset = conn.execute("SELECT * FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if asset is None:
            raise HTTPException(404, f"Asset {asset_id} not found in the catalog.")
        if asset["assigned_room_id"] == audit["room_id"]:
            raise HTTPException(409, "This asset is already on the expected list for this room.")
        try:
            conn.execute(
                """
                INSERT INTO room_audit_entries
                    (audit_id, asset_id, expected_room_id, asset_name, asset_type, serial_number, status, observation)
                VALUES (?, ?, ?, ?, ?, ?, 'unexpected', ?)
                """,
                (
                    audit_id,
                    asset_id,
                    asset["assigned_room_id"],
                    asset["name"],
                    asset["asset_type"],
                    asset["serial_number"],
                    request.observation.strip(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "This asset is already recorded in the audit.") from exc
        conn.execute("UPDATE room_audits SET updated_at = ? WHERE id = ?", (_now(), audit_id))
        return _audit_detail(conn, audit_id)

    @app.post("/api/room-audits/{audit_id}/complete", tags=["Room audits"])
    def complete_room_audit(audit_id: int, conn: DbConn) -> dict:
        audit = _get_audit(conn, audit_id)
        if audit["status"] == "completed":
            return _audit_detail(conn, audit_id)
        counts = _counts(conn, audit_id, int(audit["room_id"]))
        if counts["pending"]:
            raise HTTPException(409, f"Mark all expected assets found or not found first ({counts['pending']} pending).")
        completed_at = _now()
        conn.execute(
            "UPDATE room_audits SET status = 'completed', updated_at = ?, completed_at = ? WHERE id = ?",
            (completed_at, completed_at, audit_id),
        )
        return _audit_detail(conn, audit_id)

    @app.get("/api/room-audits/{audit_id}/export.csv", tags=["Room audits"])
    def export_room_audit(audit_id: int, conn: DbConn) -> Response:
        audit = _get_audit(conn, audit_id)
        rows = conn.execute(
            """
            SELECT e.status, e.asset_id, e.asset_name, e.asset_type, e.serial_number,
                   e.expected_room_id, e.observation, r.room_code AS expected_room_code
            FROM room_audit_entries e
            LEFT JOIN rooms r ON r.id = e.expected_room_id
            WHERE e.audit_id = ? AND e.status IN ('not_found', 'unexpected')
            ORDER BY CASE e.status WHEN 'not_found' THEN 0 ELSE 1 END, e.asset_id
            """,
            (audit_id,),
        ).fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("issue", "audited_room", "asset_id", "asset_name", "asset_type", "serial_number", "expected_room", "observation"))
        for row in rows:
            values = [
                "Not Found" if row["status"] == "not_found" else "Unexpected",
                audit["room_code"],
                row["asset_id"],
                row["asset_name"],
                row["asset_type"],
                row["serial_number"],
                row["expected_room_code"] or "Unassigned",
                row["observation"],
            ]
            writer.writerow([f"'{value}" if str(value).startswith(("=", "+", "-", "@")) else value for value in values])
        filename = f"room-audit-{audit_id}.csv"
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
