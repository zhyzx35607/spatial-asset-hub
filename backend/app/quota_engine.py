"""Department Area Quota Accounting & Over-Quota Alert Engine.

Calculates standard area quota per department:
    standard_quota_sqm = authorized_headcount * per_capita_quota_sqm + shared_allowance_sqm

Compares against actual occupied usable room area (excluding retired/leased-out rooms)
and classifies alert levels:
- `compliant`: utilization <= 90% of quota
- `warning`: 90% < utilization <= 100% of quota
- `over_quota`: 100% < utilization <= 115% of quota
- `critical`: utilization > 115% of quota
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .schemas import DepartmentQuotaItem, QuotaSummaryOut, RoomStatus

ACTIVE_DEPARTMENT_STATUSES = {
    RoomStatus.OCCUPIED.value,
    RoomStatus.RESERVED.value,
    RoomStatus.MAINTENANCE.value,
}


def classify_quota_alert(occupied_sqm: float, quota_sqm: float) -> tuple[float, float, str]:
    """Return (utilization_pct, over_quota_rate_pct, alert_level)."""
    if quota_sqm <= 0:
        if occupied_sqm <= 0:
            return (0.0, 0.0, "compliant")
        return (999.9, 100.0, "critical")

    utilization_pct = round((occupied_sqm / quota_sqm) * 100.0, 2)
    over_rate_pct = round(max(0.0, ((occupied_sqm - quota_sqm) / quota_sqm) * 100.0), 2)

    if occupied_sqm > quota_sqm * 1.15 + 1e-6:
        level = "critical"
    elif occupied_sqm > quota_sqm + 1e-6:
        level = "over_quota"
    elif occupied_sqm > quota_sqm * 0.90 + 1e-6:
        level = "warning"
    else:
        level = "compliant"

    return (utilization_pct, over_rate_pct, level)


def evaluate_department_quotas(
    departments: Sequence[Mapping[str, Any]],
    rooms: Sequence[Mapping[str, Any]],
) -> QuotaSummaryOut:
    """Aggregate room allocations by department and evaluate quota compliance."""
    by_dept: dict[int, list[Mapping[str, Any]]] = {
        int(d["id"]): [] for d in departments
    }
    for room in rooms:
        dept_id = room.get("department_id")
        status = str(room.get("status", ""))
        if dept_id is not None and int(dept_id) in by_dept and status in ACTIVE_DEPARTMENT_STATUSES:
            by_dept[int(dept_id)].append(room)

    items: list[DepartmentQuotaItem] = []
    for dept in departments:
        dept_id = int(dept["id"])
        headcount = int(dept["authorized_headcount"])
        per_capita = float(dept["per_capita_quota_sqm"])
        allowance = float(dept["shared_allowance_sqm"])
        standard_quota = round(headcount * per_capita + allowance, 2)

        dept_rooms = by_dept.get(dept_id, [])
        usable_sum = round(sum(float(r["usable_area_sqm"]) for r in dept_rooms), 2)
        gross_sum = round(sum(float(r["gross_area_sqm"]) for r in dept_rooms), 2)
        workstations = sum(int(r["workstation_capacity"]) for r in dept_rooms)
        delta_sqm = round(usable_sum - standard_quota, 2)
        utilization_pct, over_rate_pct, alert_level = classify_quota_alert(
            usable_sum, standard_quota
        )

        items.append(
            DepartmentQuotaItem(
                department_id=dept_id,
                department_code=str(dept["code"]),
                department_name=str(dept["name"]),
                category=str(dept["category"]),
                authorized_headcount=headcount,
                per_capita_quota_sqm=per_capita,
                shared_allowance_sqm=allowance,
                standard_quota_sqm=standard_quota,
                occupied_usable_area_sqm=usable_sum,
                occupied_gross_area_sqm=gross_sum,
                assigned_room_count=len(dept_rooms),
                workstation_count=workstations,
                delta_sqm=delta_sqm,
                utilization_pct=utilization_pct,
                over_quota_rate_pct=over_rate_pct,
                alert_level=alert_level,
            )
        )

    # Sort highest over-quota rate first, then utilization descending
    items.sort(key=lambda item: (-item.over_quota_rate_pct, -item.utilization_pct, item.department_code))

    over_count = sum(1 for item in items if item.alert_level in {"over_quota", "critical"})
    warning_count = sum(1 for item in items if item.alert_level == "warning")
    compliant_count = sum(1 for item in items if item.alert_level == "compliant")

    return QuotaSummaryOut(
        total_standard_quota_sqm=round(sum(i.standard_quota_sqm for i in items), 2),
        total_occupied_usable_sqm=round(sum(i.occupied_usable_area_sqm for i in items), 2),
        over_quota_department_count=over_count,
        warning_department_count=warning_count,
        compliant_department_count=compliant_count,
        items=items,
    )
