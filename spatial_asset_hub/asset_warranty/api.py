"""Warranty fields and write routes for the equipment asset catalog."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from backend.app.depreciation import money, straight_line_value


def warranty_status(expiry_date: str | date | None, today: date | None = None) -> str:
    """Classify an asset warranty using a 30-day upcoming window."""
    if expiry_date is None or expiry_date == "":
        return "none"
    expiry = expiry_date if isinstance(expiry_date, date) else date.fromisoformat(expiry_date)
    current_day = today or datetime.now(UTC).date()
    if expiry < current_day:
        return "expired"
    if expiry <= current_day + timedelta(days=30):
        return "upcoming"
    return "active"


def _validate_period(start_date: date | None, expiry_date: date | None) -> None:
    if start_date and expiry_date and expiry_date < start_date:
        raise HTTPException(status_code=422, detail="保修到期日期不能早于开始日期。")


class AssetFields(BaseModel):
    asset_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    asset_type: str = Field(min_length=1, max_length=100)
    serial_number: str | None = Field(default="", max_length=200)
    assigned_room_id: int | None = Field(default=None, gt=0)
    condition_status: str = Field(default="normal", max_length=40)
    warranty_vendor: str | None = Field(default="", max_length=200)
    warranty_start_date: date | None = None
    warranty_expiry_date: date | None = None
    purchase_date: date | None = None
    asset_original_value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    useful_life_years: int | None = Field(default=None, ge=1, le=100)

    @field_validator("asset_original_value")
    @classmethod
    def positive_money(cls, value: float | None) -> float | None:
        if value is not None and money(value) <= 0:
            raise ValueError("资产原值按分取整后需大于0。")
        return value

    @model_validator(mode="after")
    def valid_period(self) -> AssetFields:
        if self.warranty_start_date and self.warranty_expiry_date:
            if self.warranty_expiry_date < self.warranty_start_date:
                raise ValueError("保修到期日期不能早于开始日期。")
        _validate_depreciation_fields(
            self.purchase_date, self.asset_original_value, self.useful_life_years
        )
        return self


class AssetPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    asset_type: str | None = Field(default=None, min_length=1, max_length=100)
    serial_number: str | None = Field(default=None, max_length=200)
    assigned_room_id: int | None = Field(default=None, gt=0)
    condition_status: str | None = Field(default=None, min_length=1, max_length=40)
    warranty_vendor: str | None = Field(default=None, max_length=200)
    warranty_start_date: date | None = None
    warranty_expiry_date: date | None = None
    purchase_date: date | None = None
    asset_original_value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    useful_life_years: int | None = Field(default=None, ge=1, le=100)

    @field_validator("asset_original_value")
    @classmethod
    def positive_money(cls, value: float | None) -> float | None:
        if value is not None and money(value) <= 0:
            raise ValueError("资产原值按分取整后需大于0。")
        return value


def _validate_depreciation_fields(
    purchase_date: date | None,
    asset_original_value: float | None,
    useful_life_years: int | None,
) -> None:
    supplied = (purchase_date, asset_original_value, useful_life_years)
    if any(value is not None for value in supplied) and not all(
        value is not None for value in supplied
    ):
        raise ValueError("购置日期、资产原值和使用年限需同时填写。")


def _asset_out(row: sqlite3.Row) -> dict:
    expiry = row["warranty_expiry_date"]
    purchase_date = row["purchase_date"]
    original_value = row["asset_original_value"]
    useful_life_years = row["useful_life_years"]
    if purchase_date is not None and original_value is not None and useful_life_years is not None:
        accumulated, current_value = straight_line_value(
            original_value, int(useful_life_years), str(purchase_date), date.today()
        )
        accumulated_value = float(accumulated)
        current_value_amount = float(current_value)
    else:
        accumulated_value = None
        current_value_amount = None
    return {
        "asset_id": str(row["asset_id"]),
        "name": str(row["name"]),
        "asset_type": str(row["asset_type"]),
        "serial_number": str(row["serial_number"] or ""),
        "assigned_room_id": int(row["assigned_room_id"])
        if row["assigned_room_id"] is not None
        else None,
        "assigned_room_code": row["assigned_room_code"],
        "assigned_room_name": row["assigned_room_name"],
        "condition_status": str(row["condition_status"]),
        "warranty_vendor": str(row["warranty_vendor"] or ""),
        "warranty_start_date": row["warranty_start_date"],
        "warranty_expiry_date": expiry,
        "warranty_status": warranty_status(expiry),
        "purchase_date": purchase_date,
        "asset_original_value": float(money(original_value)) if original_value is not None else None,
        "useful_life_years": int(useful_life_years) if useful_life_years is not None else None,
        "accumulated_depreciation": accumulated_value,
        "current_value": current_value_amount,
    }


def _asset_by_id(conn: sqlite3.Connection, asset_id: str) -> sqlite3.Row:
    return conn.execute(
        """SELECT a.*, r.room_code AS assigned_room_code, r.room_name AS assigned_room_name
           FROM room_assets a LEFT JOIN rooms r ON r.id = a.assigned_room_id
           WHERE a.asset_id = ?""",
        (asset_id,),
    ).fetchone()


def register_asset_warranty_routes(app, get_db, auth) -> None:
    @app.post("/api/assets", tags=["Assets"], status_code=201)
    def create_asset(
        request: AssetFields,
        response: Response,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        asset_id = request.asset_id.strip()
        if not asset_id:
            raise HTTPException(status_code=422, detail="资产编号不能为空。")
        if conn.execute("SELECT 1 FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone():
            raise HTTPException(status_code=409, detail=f"资产编号 {asset_id} 已存在。")
        if request.assigned_room_id is not None and not conn.execute(
            "SELECT 1 FROM rooms WHERE id = ?", (request.assigned_room_id,)
        ).fetchone():
            raise HTTPException(status_code=422, detail="所选房间不存在。")
        _validate_period(request.warranty_start_date, request.warranty_expiry_date)
        conn.execute(
            """INSERT INTO room_assets
               (asset_id, name, asset_type, serial_number, assigned_room_id,
                condition_status, warranty_vendor, warranty_start_date, warranty_expiry_date,
                purchase_date, asset_original_value, useful_life_years)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                asset_id,
                request.name.strip(),
                request.asset_type.strip(),
                (request.serial_number or "").strip(),
                request.assigned_room_id,
                request.condition_status.strip(),
                (request.warranty_vendor or "").strip(),
                request.warranty_start_date.isoformat() if request.warranty_start_date else None,
                request.warranty_expiry_date.isoformat() if request.warranty_expiry_date else None,
                request.purchase_date.isoformat() if request.purchase_date else None,
                float(money(request.asset_original_value))
                if request.asset_original_value is not None
                else None,
                request.useful_life_years,
            ),
        )
        response.status_code = 201
        created_asset = _asset_out(_asset_by_id(conn, asset_id))
        conn.commit()
        return created_asset

    @app.patch("/api/assets/{asset_id:path}", tags=["Assets"])
    def update_asset(
        asset_id: str,
        request: AssetPatch,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager")),
    ) -> dict:
        asset = conn.execute("SELECT * FROM room_assets WHERE asset_id = ?", (asset_id,)).fetchone()
        if asset is None:
            raise HTTPException(status_code=404, detail=f"资产 {asset_id} 不存在。")
        changes = request.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="请至少填写一项要更新的内容。")
        if "assigned_room_id" in changes and changes["assigned_room_id"] is not None:
            if not conn.execute(
                "SELECT 1 FROM rooms WHERE id = ?", (changes["assigned_room_id"],)
            ).fetchone():
                raise HTTPException(status_code=422, detail="所选房间不存在。")

        start_date = changes.get("warranty_start_date", asset["warranty_start_date"])
        expiry_date = changes.get("warranty_expiry_date", asset["warranty_expiry_date"])
        start_value = date.fromisoformat(start_date) if isinstance(start_date, str) and start_date else start_date
        expiry_value = date.fromisoformat(expiry_date) if isinstance(expiry_date, str) and expiry_date else expiry_date
        _validate_period(start_value, expiry_value)

        depreciation_values = {
            "purchase_date": changes.get("purchase_date", asset["purchase_date"]),
            "asset_original_value": changes.get(
                "asset_original_value", asset["asset_original_value"]
            ),
            "useful_life_years": changes.get("useful_life_years", asset["useful_life_years"]),
        }
        if isinstance(depreciation_values["purchase_date"], str):
            depreciation_values["purchase_date"] = date.fromisoformat(
                depreciation_values["purchase_date"]
            )
        try:
            _validate_depreciation_fields(**depreciation_values)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

        for key in ("serial_number", "warranty_vendor"):
            if key in changes:
                changes[key] = (changes[key] or "").strip()
        for key in ("name", "asset_type", "condition_status"):
            if key in changes and changes[key] is not None:
                changes[key] = changes[key].strip()
        for key in ("warranty_start_date", "warranty_expiry_date"):
            if key in changes and changes[key] is not None:
                changes[key] = changes[key].isoformat()
        if "purchase_date" in changes and changes["purchase_date"] is not None:
            changes["purchase_date"] = changes["purchase_date"].isoformat()
        if "asset_original_value" in changes and changes["asset_original_value"] is not None:
            changes["asset_original_value"] = float(money(changes["asset_original_value"]))
        assignments = ", ".join(f"{key} = ?" for key in changes)
        conn.execute(
            f"UPDATE room_assets SET {assignments} WHERE asset_id = ?",
            [*changes.values(), asset_id],
        )
        updated = _asset_by_id(conn, asset_id)
        return _asset_out(updated)
