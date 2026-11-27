"""Unit and boundary tests for Department Area Quota Accounting & Alert Engine."""

from __future__ import annotations

import pytest

from app.quota_engine import classify_quota_alert, evaluate_department_quotas


@pytest.mark.parametrize(
    "occupied,quota,expected_level",
    [
        (0.0, 100.0, "compliant"),
        (90.0, 100.0, "compliant"),     # exact 90% boundary -> compliant
        (90.5, 100.0, "warning"),       # > 90% -> warning
        (100.0, 100.0, "warning"),      # exact 100% boundary -> warning (not over quota)
        (100.5, 100.0, "over_quota"),   # > 100% -> over_quota
        (115.0, 100.0, "over_quota"),   # exact 115% boundary -> over_quota
        (115.5, 100.0, "critical"),     # > 115% -> critical
        (0.0, 0.0, "compliant"),
        (25.0, 0.0, "critical"),
    ],
)
def test_classify_quota_alert_boundaries(occupied: float, quota: float, expected_level: str):
    _, _, level = classify_quota_alert(occupied, quota)
    assert level == expected_level


def test_evaluate_department_quotas_excludes_retired_and_leased_out():
    departments = [
        {
            "id": 1,
            "code": "D-01",
            "name": "算法部",
            "category": "研发",
            "authorized_headcount": 10,
            "per_capita_quota_sqm": 10.0,
            "shared_allowance_sqm": 20.0,  # standard quota = 120 sqm
        },
        {
            "id": 2,
            "code": "D-02",
            "name": "设计部",
            "category": "产品",
            "authorized_headcount": 10,
            "per_capita_quota_sqm": 8.0,
            "shared_allowance_sqm": 20.0,  # standard quota = 100 sqm
        },
    ]
    rooms = [
        # Active occupied + reserved + maintenance count towards department usage
        {"department_id": 1, "status": "occupied", "usable_area_sqm": 95.0, "gross_area_sqm": 115.0, "workstation_capacity": 12},
        {"department_id": 1, "status": "reserved", "usable_area_sqm": 45.0, "gross_area_sqm": 55.0, "workstation_capacity": 6},
        # Leased out and retired should NOT count towards internal dept quota
        {"department_id": 1, "status": "leased_out", "usable_area_sqm": 80.0, "gross_area_sqm": 100.0, "workstation_capacity": 10},
        {"department_id": 1, "status": "retired", "usable_area_sqm": 50.0, "gross_area_sqm": 60.0, "workstation_capacity": 0},
        # D-02 compliant at 75 sqm / 100 sqm
        {"department_id": 2, "status": "occupied", "usable_area_sqm": 75.0, "gross_area_sqm": 90.0, "workstation_capacity": 10},
    ]

    summary = evaluate_department_quotas(departments, rooms)
    assert summary.total_standard_quota_sqm == pytest.approx(220.0)
    assert summary.total_occupied_usable_sqm == pytest.approx(215.0)
    assert summary.over_quota_department_count == 1
    assert summary.compliant_department_count == 1

    d1 = next(i for i in summary.items if i.department_code == "D-01")
    assert d1.occupied_usable_area_sqm == pytest.approx(140.0)
    assert d1.delta_sqm == pytest.approx(20.0)
    assert d1.over_quota_rate_pct == pytest.approx(16.67, abs=0.02)
    assert d1.alert_level == "critical"
