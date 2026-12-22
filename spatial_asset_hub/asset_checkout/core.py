"""资产借还记录与状态计算。

核心函数直接接收应用现有的 :class:`sqlite3.Connection`，不依赖 FastAPI，便于
资产详情、列表、空间筛选和本地保存入口共享同一套数据行为。数据使用已有的
``room_assets`` 与 ``equipment_loans`` 表；``ensure_checkout_schema`` 可在旧库
启动时安全补齐本功能需要的列。
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from spatial_asset_hub.asset_models import attach_model_previews

UPCOMING_DAYS = 7
ACTIVE_STATUSES = ("checked_out", "upcoming", "overdue")
CHECKOUT_STATUSES = ("all", "checked_out", "upcoming", "overdue", "returned")
LoanStatus = Literal["checked_out", "upcoming", "overdue", "returned"]
AssetAvailability = Literal["available", "checked_out"]


class CheckoutError(ValueError):
    """借还操作无法完成。"""


class AssetNotFound(CheckoutError):
    """资产不存在。"""


class AssetAlreadyCheckedOut(CheckoutError):
    """资产已有未归还记录。"""


class LoanNotFound(CheckoutError):
    """借用记录不存在。"""


class LoanAlreadyReturned(CheckoutError):
    """借用记录已经归还。"""


def utc_now() -> datetime:
    """返回不带微秒的 UTC 时间，便于稳定持久化和比较。"""

    return datetime.now(UTC).replace(microsecond=0)


def today() -> date:
    return utc_now().date()


def _as_date(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise CheckoutError("预计归还日期必须使用 YYYY-MM-DD 格式。") from exc


def _as_datetime(value: datetime | str | None) -> str:
    if value is None:
        return utc_now().isoformat()
    if isinstance(value, datetime):
        parsed = value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).replace(microsecond=0).isoformat()
    return str(value)


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def ensure_checkout_schema(conn: sqlite3.Connection) -> None:
    """为旧数据库补齐资产借还字段和唯一活动记录约束。

    主应用的 ``init_schema`` 已创建 ``equipment_loans``。这里仍然使用幂等
    migration，使独立的本地保存入口和从旧版本升级的数据库也能直接调用。
    """

    # 应用连接默认已配置 ``sqlite3.Row``，但本地保存入口可能直接使用
    # ``sqlite3.connect``。在这种情况下统一设置行工厂，保证返回值始终是
    # 可按列名读取的字典结构；已有自定义工厂则保持不变。
    if conn.row_factory is None:
        conn.row_factory = sqlite3.Row

    conn.execute(
        """CREATE TABLE IF NOT EXISTS equipment_loans (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               asset_id TEXT NOT NULL REFERENCES room_assets(asset_id) ON DELETE CASCADE,
               borrower TEXT NOT NULL,
               handled_by TEXT NOT NULL DEFAULT '',
               contact_note TEXT NOT NULL DEFAULT '',
               checked_out_at TEXT NOT NULL,
               due_date TEXT NOT NULL,
               handoff_note TEXT NOT NULL DEFAULT '',
               returned_at TEXT,
               return_handled_by TEXT NOT NULL DEFAULT '',
               return_note TEXT NOT NULL DEFAULT '',
               due_date_updated_at TEXT,
               due_date_updated_by TEXT NOT NULL DEFAULT '',
               due_date_change_note TEXT NOT NULL DEFAULT ''
           )"""
    )
    columns = {
        str(item["name"])
        for item in conn.execute("PRAGMA table_info(equipment_loans)").fetchall()
    }
    additions = {
        "handled_by": "TEXT NOT NULL DEFAULT ''",
        "contact_note": "TEXT NOT NULL DEFAULT ''",
        "handoff_note": "TEXT NOT NULL DEFAULT ''",
        "return_handled_by": "TEXT NOT NULL DEFAULT ''",
        "return_note": "TEXT NOT NULL DEFAULT ''",
        "due_date_updated_at": "TEXT",
        "due_date_updated_by": "TEXT NOT NULL DEFAULT ''",
        "due_date_change_note": "TEXT NOT NULL DEFAULT ''",
    }
    for name, declaration in additions.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE equipment_loans ADD COLUMN {name} {declaration}")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_equipment_one_active_per_asset "
        "ON equipment_loans(asset_id) WHERE returned_at IS NULL"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_equipment_due_date "
        "ON equipment_loans(due_date) WHERE returned_at IS NULL"
    )


def loan_status(loan: dict[str, Any], on: date | None = None) -> LoanStatus:
    """计算一条借用记录的当前状态。"""

    if loan.get("returned_at") is not None:
        return "returned"
    due = _as_date(loan["due_date"])
    current_day = on or today()
    if due < current_day:
        return "overdue"
    if due <= current_day + timedelta(days=UPCOMING_DAYS):
        return "upcoming"
    return "checked_out"


def _loan_item(row: sqlite3.Row | dict[str, Any], on: date | None = None) -> dict[str, Any]:
    item = dict(row)
    item["loan_id"] = item.get("loan_id", item.get("id"))
    item["status"] = loan_status(item, on)
    current_day = on or today()
    item["overdue_days"] = (
        max(0, (current_day - _as_date(item["due_date"])).days)
        if item.get("returned_at") is None
        else 0
    )
    return item


def _active_loan(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM equipment_loans WHERE asset_id = ? AND returned_at IS NULL "
        "ORDER BY id DESC LIMIT 1",
        (asset_id,),
    ).fetchone()


def checkout_asset(
    conn: sqlite3.Connection,
    asset_id: str,
    borrower: str,
    due_date: date | str,
    *,
    contact_note: str = "",
    handoff_note: str = "",
    handled_by: str = "",
    checked_out_at: datetime | str | None = None,
) -> dict[str, Any]:
    """登记资产借出并返回新记录。

    ``due_date`` 允许先登记为过去日期，便于补录真实记录；是否逾期由状态
    计算决定。借用人必须填写非空文本，活动记录由数据库唯一索引保护。
    """

    ensure_checkout_schema(conn)
    clean_asset_id = str(asset_id).strip()
    clean_borrower = str(borrower).strip()
    if not clean_asset_id:
        raise AssetNotFound("资产编号不能为空。")
    if not conn.execute(
        "SELECT 1 FROM room_assets WHERE asset_id = ?", (clean_asset_id,)
    ).fetchone():
        raise AssetNotFound(f"未找到资产 {clean_asset_id}。")
    if not clean_borrower:
        raise CheckoutError("借用人不能为空。")
    if _active_loan(conn, clean_asset_id) is not None:
        raise AssetAlreadyCheckedOut("该资产尚未归还，请先完成归还登记。")
    due = _as_date(due_date)
    try:
        cursor = conn.execute(
            """INSERT INTO equipment_loans
               (asset_id, borrower, handled_by, contact_note, checked_out_at,
                due_date, handoff_note)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                clean_asset_id,
                clean_borrower,
                str(handled_by).strip(),
                str(contact_note).strip(),
                _as_datetime(checked_out_at),
                due.isoformat(),
                str(handoff_note).strip(),
            ),
        )
    except sqlite3.IntegrityError as exc:
        if _active_loan(conn, clean_asset_id) is not None:
            raise AssetAlreadyCheckedOut("该资产尚未归还，请先完成归还登记。") from exc
        raise
    row = conn.execute(
        "SELECT * FROM equipment_loans WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    assert row is not None
    return _loan_item(row)


def update_due_date(
    conn: sqlite3.Connection,
    loan_id: int,
    due_date: date | str,
    *,
    updated_by: str = "",
    change_note: str = "",
) -> dict[str, Any]:
    """修改尚未归还记录的预计归还日期，并保留修改痕迹。"""

    ensure_checkout_schema(conn)
    row = conn.execute("SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)).fetchone()
    if row is None:
        raise LoanNotFound(f"未找到借用记录 {loan_id}。")
    if row["returned_at"] is not None:
        raise LoanAlreadyReturned("已归还的借用记录不能修改预计归还日期。")
    due = _as_date(due_date)
    conn.execute(
        """UPDATE equipment_loans
           SET due_date = ?, due_date_updated_at = ?, due_date_updated_by = ?,
               due_date_change_note = ?
           WHERE id = ?""",
        (
            due.isoformat(),
            utc_now().isoformat(),
            str(updated_by).strip(),
            str(change_note).strip(),
            loan_id,
        ),
    )
    updated = conn.execute("SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)).fetchone()
    assert updated is not None
    return _loan_item(updated)


def return_asset(
    conn: sqlite3.Connection,
    loan_id: int,
    *,
    return_note: str = "",
    return_handled_by: str = "",
    returned_at: datetime | str | None = None,
) -> dict[str, Any]:
    """登记归还，保留完整借用历史。"""

    ensure_checkout_schema(conn)
    row = conn.execute("SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)).fetchone()
    if row is None:
        raise LoanNotFound(f"未找到借用记录 {loan_id}。")
    if row["returned_at"] is not None:
        raise LoanAlreadyReturned("该资产已登记归还。")
    conn.execute(
        """UPDATE equipment_loans
           SET returned_at = ?, return_note = ?, return_handled_by = ?
           WHERE id = ?""",
        (
            _as_datetime(returned_at),
            str(return_note).strip(),
            str(return_handled_by).strip(),
            loan_id,
        ),
    )
    updated = conn.execute("SELECT * FROM equipment_loans WHERE id = ?", (loan_id,)).fetchone()
    assert updated is not None
    return _loan_item(updated)


def asset_status(conn: sqlite3.Connection, asset_id: str, on: date | None = None) -> dict[str, Any]:
    """返回资产当前可借状态及活动借用信息。"""

    ensure_checkout_schema(conn)
    asset = conn.execute(
        """SELECT a.*, r.room_code AS assigned_room_code,
                  r.room_name AS assigned_room_name
           FROM room_assets a
           LEFT JOIN rooms r ON r.id = a.assigned_room_id
           WHERE a.asset_id = ?""",
        (asset_id,),
    ).fetchone()
    if asset is None:
        raise AssetNotFound(f"未找到资产 {asset_id}。")
    loan = _active_loan(conn, str(asset_id))
    asset_item = dict(asset)
    active = _loan_item(loan, on) if loan is not None else None
    due_status = (
        active["status"]
        if active is not None and active["status"] in {"overdue", "upcoming"}
        else None
    )
    asset_item.update(
        {
            "availability": "checked_out" if active is not None else "available",
            "current_holder": active["borrower"] if active else None,
            "current_loan_id": active["id"] if active else None,
            "checkout_due_date": active["due_date"] if active else None,
            "due_status": due_status,
            "current_loan": active,
        }
    )
    return asset_item


def loan_history(conn: sqlite3.Connection, asset_id: str, on: date | None = None) -> list[dict[str, Any]]:
    """按借出时间倒序返回资产全部借还历史。"""

    ensure_checkout_schema(conn)
    if not conn.execute(
        "SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)
    ).fetchone():
        raise AssetNotFound(f"未找到资产 {asset_id}。")
    rows = conn.execute(
        "SELECT * FROM equipment_loans WHERE asset_id = "
        "? ORDER BY checked_out_at DESC, id DESC",
        (asset_id,),
    ).fetchall()
    return [_loan_item(row, on) for row in rows]


def asset_detail(conn: sqlite3.Connection, asset_id: str, on: date | None = None) -> dict[str, Any]:
    """组合资产、当前借用和按时间排列的历史。"""

    asset = asset_status(conn, asset_id, on)
    attach_model_previews(conn, [asset])
    history = loan_history(conn, asset_id, on)
    current = next((item for item in history if item.get("returned_at") is None), None)
    asset["current_loan"] = current
    return {"asset": asset, "current_loan": current, "history": history}


def list_assets(
    conn: sqlite3.Connection,
    *,
    availability: str = "all",
    query: str = "",
    asset_type: str = "",
    tag: str = "",
    file_format: str = "",
    preview_status: str | None = None,
    on: date | None = None,
) -> list[dict[str, Any]]:
    """列出资产并支持状态、类型、标签、模型格式和预览筛选。"""

    ensure_checkout_schema(conn)
    clauses: list[str] = []
    params: list[str] = []
    clean_asset_type = asset_type.strip()
    clean_tag = tag.strip()
    clean_file_format = file_format.strip().removeprefix(".").strip().upper()
    if clean_asset_type:
        clauses.append("a.asset_type = ?")
        params.append(clean_asset_type)
    if clean_tag:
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
        params.append(clean_tag)
    if clean_file_format:
        if clean_file_format == "未知格式":
            format_match = (
                "(instr(filtered_model.filename, '.') = 0 "
                "OR substr(filtered_model.filename, -1) = '.' "
                "OR (substr(filtered_model.filename, 1, 1) = '.' "
                "AND instr(substr(filtered_model.filename, 2), '.') = 0))"
            )
            format_params: list[str] = []
        else:
            format_match = (
                "UPPER(substr(filtered_model.filename, -(length(?) + 1))) = '.' || ?"
            )
            format_params = [clean_file_format, clean_file_format]
        clauses.append(
            f"""EXISTS (
                SELECT 1 FROM asset_models AS filtered_model
                WHERE filtered_model.asset_id = a.asset_id
                  AND {format_match}
            )"""
        )
        params.extend(format_params)
    if preview_status == "available":
        clauses.append(
            """EXISTS (
                SELECT 1 FROM asset_models AS preview_model
                WHERE preview_model.asset_id = a.asset_id
                  AND preview_model.triangle_count
            )"""
        )
    elif preview_status == "missing":
        clauses.append(
            """NOT EXISTS (
                SELECT 1 FROM asset_models AS preview_model
                WHERE preview_model.asset_id = a.asset_id
                  AND preview_model.triangle_count
            )"""
        )
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""SELECT a.asset_id
           FROM room_assets a
           {where}
           ORDER BY a.asset_id"""
        ,
        params,
    ).fetchall()
    assets = [asset_status(conn, str(row["asset_id"]), on) for row in rows]
    if availability == "available":
        assets = [item for item in assets if item["availability"] == "available"]
    elif availability == "checked_out":
        assets = [item for item in assets if item["availability"] == "checked_out"]
    elif availability in {"overdue", "upcoming"}:
        assets = [item for item in assets if item["due_status"] == availability]
    elif availability not in {"all", ""}:
        raise CheckoutError(f"不支持的资产状态筛选：{availability}。")
    needle = query.strip().casefold()
    if needle:
        fields = (
            "asset_id",
            "name",
            "asset_type",
            "serial_number",
            "assigned_room_code",
            "assigned_room_name",
            "current_holder",
        )
        assets = [
            item
            for item in assets
            if any(needle in str(item.get(field) or "").casefold() for field in fields)
        ]
    attach_model_previews(conn, assets)
    return assets


def list_loans(
    conn: sqlite3.Connection,
    *,
    borrower: str = "",
    status: str = "checked_out",
    due_from: date | str | None = None,
    due_to: date | str | None = None,
    on: date | None = None,
) -> list[dict[str, Any]]:
    """列出借还记录，默认只显示当前在借记录。"""

    ensure_checkout_schema(conn)
    if status not in CHECKOUT_STATUSES:
        raise CheckoutError(f"不支持的借还状态筛选：{status}。")
    start = _as_date(due_from) if due_from is not None else None
    end = _as_date(due_to) if due_to is not None else None
    if start is not None and end is not None and start > end:
        raise CheckoutError("起始到期日不能晚于结束到期日。")
    rows = conn.execute(
        """SELECT l.*, a.name, a.asset_type, a.serial_number,
                  a.assigned_room_id, r.room_code AS assigned_room_code,
                  r.room_name AS assigned_room_name
           FROM equipment_loans l
           JOIN room_assets a ON a.asset_id = l.asset_id
           LEFT JOIN rooms r ON r.id = a.assigned_room_id
           ORDER BY l.due_date ASC, l.asset_id ASC, l.id DESC"""
    ).fetchall()
    items = [_loan_item(row, on) for row in rows]
    if status == "checked_out":
        # The list filter means every active loan; keep upcoming and overdue
        # loans in this view as well as loans due later.
        items = [item for item in items if item.get("returned_at") is None]
    elif status != "all":
        items = [item for item in items if item["status"] == status]
    if start is not None:
        items = [item for item in items if _as_date(item["due_date"]) >= start]
    if end is not None:
        items = [item for item in items if _as_date(item["due_date"]) <= end]
    needle = borrower.strip().casefold()
    if needle:
        items = [item for item in items if needle in str(item["borrower"]).casefold()]
    return items


# 常用别名，方便路由层按语义调用。
extend_loan = update_due_date
return_loan = return_asset
current_asset_status = asset_status


__all__ = [
    "ACTIVE_STATUSES",
    "CHECKOUT_STATUSES",
    "AssetAlreadyCheckedOut",
    "AssetNotFound",
    "CheckoutError",
    "LoanAlreadyReturned",
    "LoanNotFound",
    "asset_detail",
    "asset_status",
    "checkout_asset",
    "current_asset_status",
    "ensure_checkout_schema",
    "extend_loan",
    "list_assets",
    "list_loans",
    "loan_history",
    "loan_status",
    "return_asset",
    "return_loan",
    "today",
    "update_due_date",
    "utc_now",
]
