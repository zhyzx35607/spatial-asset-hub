"""Annual straight-line depreciation reports for catalog assets."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Query
from fastapi.responses import Response

from .depreciation import money, straight_line_value


def _report_rows(
    conn: sqlite3.Connection,
    room_id: int | None,
    asset_type: str | None,
    selected_year: int | None,
) -> tuple[list[dict], dict, list[int], list[dict], list[str]]:
    clauses = [
        "a.purchase_date IS NOT NULL",
        "a.asset_original_value > 0",
        "a.useful_life_years > 0",
    ]
    assets = conn.execute(
        """SELECT a.asset_id, a.purchase_date, a.asset_original_value,
                  a.useful_life_years, a.asset_type, a.assigned_room_id,
                  r.room_code, r.room_name
           FROM room_assets a LEFT JOIN rooms r ON r.id = a.assigned_room_id
           WHERE """ + " AND ".join(clauses) + " ORDER BY a.asset_id",
    ).fetchall()

    current_year = date.today().year
    purchase_years = [date.fromisoformat(str(asset["purchase_date"])).year for asset in assets]
    first_year = min(purchase_years, default=current_year)
    years = list(range(first_year, current_year + 1)) if first_year <= current_year else [current_year]
    report_years = years if selected_year is None else [selected_year]
    spaces_by_id = {
        int(asset["assigned_room_id"]): {
            "room_id": int(asset["assigned_room_id"]),
            "room_code": str(asset["room_code"]),
            "room_name": str(asset["room_name"]),
        }
        for asset in assets
        if asset["assigned_room_id"] is not None
    }
    spaces = sorted(spaces_by_id.values(), key=lambda space: (space["room_code"], space["room_name"]))
    asset_types = sorted({str(asset["asset_type"]) for asset in assets})
    filtered_assets = [
        asset
        for asset in assets
        if (room_id is None or asset["assigned_room_id"] == room_id)
        and (asset_type is None or str(asset["asset_type"]) == asset_type)
    ]

    grouped: dict[tuple, dict] = {}
    for asset in filtered_assets:
        purchase_date = date.fromisoformat(str(asset["purchase_date"]))
        original_value = money(asset["asset_original_value"])
        useful_life_years = int(asset["useful_life_years"])
        for year in report_years:
            if purchase_date.year > year:
                continue
            accumulated, current_value = straight_line_value(
                original_value, useful_life_years, purchase_date, date(year, 12, 31)
            )
            if year == 1:
                previous_accumulated = 0
            else:
                previous_accumulated, _ = straight_line_value(
                    original_value, useful_life_years, purchase_date, date(year - 1, 12, 31)
                )
            key = (
                year,
                int(asset["assigned_room_id"]) if asset["assigned_room_id"] is not None else None,
                asset["room_code"],
                asset["room_name"],
                str(asset["asset_type"]),
            )
            row = grouped.setdefault(
                key,
                {
                    "year": year,
                    "room_id": key[1],
                    "room_code": str(asset["room_code"]) if asset["room_code"] is not None else None,
                    "room_name": str(asset["room_name"]) if asset["room_name"] is not None else None,
                    "asset_type": key[4],
                    "asset_count": 0,
                    "original_value": Decimal("0.00"),
                    "annual_depreciation": Decimal("0.00"),
                    "accumulated_depreciation": Decimal("0.00"),
                    "net_book_value": Decimal("0.00"),
                },
            )
            row["asset_count"] += 1
            row["original_value"] += original_value
            row["annual_depreciation"] += accumulated - previous_accumulated
            row["accumulated_depreciation"] += accumulated
            row["net_book_value"] += current_value

    rows = sorted(grouped.values(), key=lambda row: (row["year"], row["room_code"] or "", row["asset_type"]))
    totals_year = selected_year if selected_year is not None else current_year
    totals = {
        "asset_count": 0,
        "original_value": Decimal("0.00"),
        "annual_depreciation": Decimal("0.00"),
        "accumulated_depreciation": Decimal("0.00"),
        "net_book_value": Decimal("0.00"),
    }
    for row in rows:
        if row["year"] == totals_year:
            for field in totals:
                totals[field] += row[field]
    monetary_fields = (
        "original_value",
        "annual_depreciation",
        "accumulated_depreciation",
        "net_book_value",
    )
    for row in rows:
        for field in monetary_fields:
            row[field] = float(row[field])
    for field in monetary_fields:
        totals[field] = float(totals[field])
    return rows, totals, years, spaces, asset_types


def register_asset_depreciation_routes(app, get_db, auth) -> None:
    @app.get("/api/reports/asset-depreciation.json", tags=["Asset depreciation"])
    def asset_depreciation_report(
        room_id: Annotated[int | None, Query(gt=0)] = None,
        asset_type: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
        year: Annotated[int | None, Query(ge=1, le=9999)] = None,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> dict:
        rows, totals, years, spaces, asset_types = _report_rows(conn, room_id, asset_type, year)
        return {
            "as_of_date": date(year or date.today().year, 12, 31).isoformat(),
            "filters": {
                "spaces": spaces,
                "asset_types": asset_types,
                "years": years,
            },
            "items": rows,
            "totals": totals,
        }

    @app.get("/api/reports/asset-depreciation.csv", tags=["Asset depreciation"])
    def export_asset_depreciation_csv(
        room_id: Annotated[int | None, Query(gt=0)] = None,
        asset_type: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
        year: Annotated[int | None, Query(ge=1, le=9999)] = None,
        conn: sqlite3.Connection = Depends(get_db),
        _principal=Depends(auth.require_roles("admin", "manager", "requester", "auditor")),
    ) -> Response:
        rows, _, _, _, _ = _report_rows(conn, room_id, asset_type, year)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("年份", "空间编号", "空间名称", "资产类别", "资产数量", "资产原值", "当年折旧", "累计折旧", "年末净值"))
        for row in rows:
            writer.writerow(
                (
                    row["year"],
                    row["room_code"] or "未分配",
                    row["room_name"] or "未分配",
                    row["asset_type"],
                    row["asset_count"],
                    f"{row['original_value']:.2f}",
                    f"{row['annual_depreciation']:.2f}",
                    f"{row['accumulated_depreciation']:.2f}",
                    f"{row['net_book_value']:.2f}",
                )
            )
        return Response(
            output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="asset-depreciation.csv"'},
        )
