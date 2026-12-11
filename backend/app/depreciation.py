"""Decimal fixed-asset schedules with an exact residual-value floor."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum


class Method(str, Enum):
    STRAIGHT_LINE = "straight_line"
    DOUBLE_DECLINING = "double_declining"
    SUM_OF_YEARS = "sum_of_years"


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def straight_line_value(cost, useful_life_years, purchase_date, as_of_date=None):
    """Return accumulated depreciation and book value using whole-month periods."""
    cost = money(cost)
    purchase_date = (
        date.fromisoformat(purchase_date)
        if isinstance(purchase_date, str)
        else purchase_date
    )
    as_of_date = as_of_date or date.today()
    if purchase_date > as_of_date:
        elapsed_months = 0
    else:
        elapsed_months = (
            (as_of_date.year - purchase_date.year) * 12
            + as_of_date.month
            - purchase_date.month
            + 1
        )
    total_months = useful_life_years * 12
    depreciated_months = min(elapsed_months, total_months)
    accumulated = money(cost * depreciated_months / total_months)
    return accumulated, money(cost - accumulated)


def depreciation_schedule(cost, residual, years, method=Method.STRAIGHT_LINE, monthly=False):
    """Build an annual or monthly schedule; monthly cash flows sum exactly to each year's expense."""
    cost, residual = money(cost), money(residual)
    method = Method(method)
    if not 1 <= years <= 100 or not 0 <= residual <= cost:
        raise ValueError("Expected positive life up to 100 years and 0 ≤ residual ≤ cost.")
    book = cost
    rows = []
    for year in range(1, years + 1):
        remaining = years - year + 1
        if method == Method.DOUBLE_DECLINING:
            amount = max(book * 2 / years, (book - residual) / remaining)
        elif method == Method.SUM_OF_YEARS:
            amount = (cost - residual) * remaining * 2 / (years * (years + 1))
        else:
            amount = (cost - residual) / years
        amount = book - residual if remaining == 1 else min(book - residual, money(amount))
        periods = 12 if monthly else 1
        for period in range(1, periods + 1):
            previous = book
            target_depreciation = money(amount * period / periods)
            if period == periods:
                target_depreciation = amount - sum(
                    (row["depreciation"] for row in rows if row["year"] == year), Decimal("0")
                )
            book = max(residual, book - target_depreciation)
            rows.append(dict(year=year, month=period if monthly else None,
                             opening=previous, depreciation=previous - book,
                             accumulated=cost - book, closing=book))
    return rows
