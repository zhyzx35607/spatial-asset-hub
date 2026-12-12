"""资产借还核心能力。

该包只负责借还记录、当前状态和历史查询。HTTP 路由由应用入口按需注册，
这样资产详情、资产列表和空间筛选可以共用同一套状态计算。
"""

from .core import (
    ACTIVE_STATUSES,
    CHECKOUT_STATUSES,
    AssetAlreadyCheckedOut,
    AssetNotFound,
    LoanAlreadyReturned,
    LoanNotFound,
    CheckoutError,
    asset_detail,
    asset_status,
    checkout_asset,
    current_asset_status,
    ensure_checkout_schema,
    extend_loan,
    list_assets,
    list_loans,
    loan_history,
    loan_status,
    return_asset,
    return_loan,
    today,
    update_due_date,
    utc_now,
)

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
