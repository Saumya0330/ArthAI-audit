"""Tally's built-in (reserved) groups and voucher types.

Tally exports usually contain only *user-created* masters; the reserved groups such as
"Sundry Debtors" or "Sales Accounts" are implicit. Without these defaults every ledger that
sits under a reserved group would fail reference resolution. They are added to each snapshot
when the export does not define them (flagged ``attrs.synthetic = true``).
"""
from __future__ import annotations

# (name, parent or None for a primary group, nature)
# nature ∈ asset | liability | income | expense
DEFAULT_GROUPS: list[tuple[str, str | None, str]] = [
    # Primary groups
    ("Branch / Divisions", None, "liability"),
    ("Capital Account", None, "liability"),
    ("Current Assets", None, "asset"),
    ("Current Liabilities", None, "liability"),
    ("Direct Expenses", None, "expense"),
    ("Direct Incomes", None, "income"),
    ("Fixed Assets", None, "asset"),
    ("Indirect Expenses", None, "expense"),
    ("Indirect Incomes", None, "income"),
    ("Investments", None, "asset"),
    ("Loans (Liability)", None, "liability"),
    ("Misc. Expenses (ASSET)", None, "asset"),
    ("Purchase Accounts", None, "expense"),
    ("Sales Accounts", None, "income"),
    ("Suspense A/c", None, "liability"),
    # Legacy primary names still seen in older exports
    ("Expenses (Direct)", None, "expense"),
    ("Expenses (Indirect)", None, "expense"),
    ("Income (Direct)", None, "income"),
    ("Income (Indirect)", None, "income"),
    # Sub-groups
    ("Bank Accounts", "Current Assets", "asset"),
    ("Bank OD A/c", "Loans (Liability)", "liability"),
    ("Cash-in-Hand", "Current Assets", "asset"),
    ("Deposits (Asset)", "Current Assets", "asset"),
    ("Duties & Taxes", "Current Liabilities", "liability"),
    ("Loans & Advances (Asset)", "Current Assets", "asset"),
    ("Provisions", "Current Liabilities", "liability"),
    ("Reserves & Surplus", "Capital Account", "liability"),
    ("Secured Loans", "Loans (Liability)", "liability"),
    ("Stock-in-Hand", "Current Assets", "asset"),
    ("Sundry Creditors", "Current Liabilities", "liability"),
    ("Sundry Debtors", "Current Assets", "asset"),
    ("Unsecured Loans", "Loans (Liability)", "liability"),
]

# Parent values that mean "this is a top-level group".
PRIMARY_PARENT_NAMES = frozenset({"", "primary"})

# Built-in voucher types. For built-ins, base_type == name.
DEFAULT_VOUCHER_TYPES: list[str] = [
    "Contra", "Credit Note", "Debit Note", "Delivery Note", "Journal", "Material In",
    "Material Out", "Memorandum", "Payment", "Physical Stock", "Purchase", "Purchase Order",
    "Receipt", "Receipt Note", "Rejections In", "Rejections Out", "Reversing Journal",
    "Sales", "Sales Order", "Stock Journal", "Job Work In Order", "Job Work Out Order",
]
