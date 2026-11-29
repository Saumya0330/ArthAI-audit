"""Layout of the vertical Balance Sheet and the Statement of Profit and Loss (M8 sections 1, 6.3). Presentation data, ``[VERIFY]``
against the ICAI Guidance Note on Financial Statements of Non-Corporate Entities.

A line is one of:
  * ``head``    - the sum of the ledgers placed in a presented head (``heads``); sign +1 for assets / expenses, -1 for equity /
                  liabilities / income (so every amount reads in its natural direction);
  * ``sum``     - the sum of other lines (``children``, optionally subtracting ``minus``);
  * ``special`` - computed by the engine (profit for the year, changes in inventories, profit before tax, ...).
Lines whose current and previous amounts are both zero are left out unless ``always`` is set.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LineDef:
    code: str
    label: str
    level: int
    kind: str  # header | head | sum | special | sub
    heads: tuple[str, ...] = ()
    children: tuple[str, ...] = ()
    minus: tuple[str, ...] = ()
    note: str | None = None
    always: bool = False
    is_total: bool = False
    sub_of: str | None = None  # a 'sub' line is shown under its parent and is NOT added again to totals


def H(code, label, level, heads, note=None, always=False):
    return LineDef(code, label, level, "head", heads=tuple(heads), note=note, always=always)


def S(code, label, level, children, minus=(), is_total=False, always=True):
    return LineDef(code, label, level, "sum", children=tuple(children), minus=tuple(minus), is_total=is_total, always=always)


BALANCE_SHEET: tuple[LineDef, ...] = (
    LineDef("BS.H_EQL", "EQUITY AND LIABILITIES", 0, "header"),
    S("BS.OF", "Owners' funds", 1, ["BS.OF.CAPITAL", "BS.OF.CURRENT", "BS.OF.RESERVES", "BS.OF.PROFIT", "EQ.DRAWINGS"]),
    H("BS.OF.CAPITAL", "Capital accounts", 2, ["BS.OF.CAPITAL"], "CAPITAL", always=True),
    H("BS.OF.CURRENT", "Current accounts", 2, ["BS.OF.CURRENT"], "CAPITAL"),
    H("BS.OF.RESERVES", "Reserves and surplus", 2, ["BS.OF.RESERVES"], "CAPITAL"),
    LineDef("BS.OF.PROFIT", "Profit / (loss) for the year", 2, "special", always=True),
    H("EQ.DRAWINGS", "Less: Drawings", 2, ["EQ.DRAWINGS"], "CAPITAL"),
    S("BS.NCL", "Non-current liabilities", 1, ["BS.NCL.BORROWINGS", "BS.NCL.DTL", "BS.NCL.OTHER", "BS.NCL.PROVISIONS"]),
    H("BS.NCL.BORROWINGS", "Long-term borrowings", 2, ["BS.NCL.BORROWINGS"], "BORROWINGS"),
    H("BS.NCL.DTL", "Deferred tax liabilities (net)", 2, ["BS.NCL.DTL"], "OTHER_LIABILITIES"),
    H("BS.NCL.OTHER", "Other long-term liabilities", 2, ["BS.NCL.OTHER"], "OTHER_LIABILITIES"),
    H("BS.NCL.PROVISIONS", "Long-term provisions", 2, ["BS.NCL.PROVISIONS"], "PROVISIONS"),
    S("BS.CL", "Current liabilities", 1, ["BS.CL.BORROWINGS", "BS.CL.TRADE_PAYABLES", "BS.CL.OTHER", "BS.CL.PROVISIONS"]),
    H("BS.CL.BORROWINGS", "Short-term borrowings", 2, ["BS.CL.BORROWINGS"], "BORROWINGS"),
    H("BS.CL.TRADE_PAYABLES", "Trade payables", 2, ["BS.CL.TRADE_PAYABLES"], "TRADE_PAYABLES"),
    LineDef("BS.CL.TRADE_PAYABLES.MSE", "(i) Total outstanding dues of micro and small enterprises", 3, "sub", note="TRADE_PAYABLES", sub_of="BS.CL.TRADE_PAYABLES"),
    LineDef("BS.CL.TRADE_PAYABLES.OTHERS", "(ii) Total outstanding dues of creditors other than micro and small enterprises", 3, "sub", note="TRADE_PAYABLES", sub_of="BS.CL.TRADE_PAYABLES"),
    H("BS.CL.OTHER", "Other current liabilities", 2, ["BS.CL.OTHER"], "OTHER_LIABILITIES"),
    H("BS.CL.PROVISIONS", "Short-term provisions", 2, ["BS.CL.PROVISIONS"], "PROVISIONS"),
    S("BS.TOTAL_EL", "TOTAL EQUITY AND LIABILITIES", 0, ["BS.OF", "BS.NCL", "BS.CL"], is_total=True),
    LineDef("BS.H_AS", "ASSETS", 0, "header"),
    S("BS.NCA", "Non-current assets", 1, ["BS.NCA.PPE", "BS.NCA.INTANGIBLES", "BS.NCA.CWIP", "BS.NCA.INTANGIBLES_UD", "BS.NCA.INVESTMENTS", "BS.NCA.DTA",
                                         "BS.NCA.LOANS_ADVANCES", "BS.NCA.OTHER"]),
    H("BS.NCA.PPE", "Property, plant and equipment", 2, ["BS.NCA.PPE"], "PPE"),
    H("BS.NCA.INTANGIBLES", "Intangible assets", 2, ["BS.NCA.INTANGIBLES"], "PPE"),
    H("BS.NCA.CWIP", "Capital work-in-progress", 2, ["BS.NCA.CWIP"], "PPE"),
    H("BS.NCA.INTANGIBLES_UD", "Intangible assets under development", 2, ["BS.NCA.INTANGIBLES_UD"], "PPE"),
    H("BS.NCA.INVESTMENTS", "Non-current investments", 2, ["BS.NCA.INVESTMENTS"], "INVESTMENTS"),
    H("BS.NCA.DTA", "Deferred tax assets (net)", 2, ["BS.NCA.DTA"], "OTHER_ASSETS"),
    H("BS.NCA.LOANS_ADVANCES", "Long-term loans and advances", 2, ["BS.NCA.LOANS_ADVANCES"], "LOANS_ADVANCES"),
    H("BS.NCA.OTHER", "Other non-current assets", 2, ["BS.NCA.OTHER"], "OTHER_ASSETS"),
    S("BS.CA", "Current assets", 1, ["BS.CA.INVESTMENTS", "BS.CA.INVENTORIES", "BS.CA.TRADE_RECEIVABLES", "BS.CA.CASH_BANK", "BS.CA.LOANS_ADVANCES", "BS.CA.OTHER"]),
    H("BS.CA.INVESTMENTS", "Current investments", 2, ["BS.CA.INVESTMENTS"], "INVESTMENTS"),
    H("BS.CA.INVENTORIES", "Inventories", 2, ["BS.CA.INVENTORIES"], "INVENTORIES"),
    H("BS.CA.TRADE_RECEIVABLES", "Trade receivables", 2, ["BS.CA.TRADE_RECEIVABLES"], "RECEIVABLES"),
    H("BS.CA.CASH_BANK", "Cash and bank balances", 2, ["BS.CA.CASH_BANK"], "CASH_BANK"),
    H("BS.CA.LOANS_ADVANCES", "Short-term loans and advances", 2, ["BS.CA.LOANS_ADVANCES"], "LOANS_ADVANCES"),
    H("BS.CA.OTHER", "Other current assets", 2, ["BS.CA.OTHER"], "OTHER_ASSETS"),
    H("BS.SUSPENSE", "Suspense and unmapped balances (to be cleared)", 1, ["SYS.SUSPENSE", "UNMAPPED"]),
    S("BS.TOTAL_AS", "TOTAL ASSETS", 0, ["BS.NCA", "BS.CA", "BS.SUSPENSE"], is_total=True),
)

PROFIT_AND_LOSS: tuple[LineDef, ...] = (
    H("PL.REV_OPS", "Revenue from operations", 1, ["PL.REV.OPERATIONS"], "REVENUE", always=True),
    H("PL.OTHER_INC", "Other income", 1, ["PL.REV.OTHER_INCOME"], "OTHER_INCOME"),
    S("PL.TOTAL_INC", "Total income", 0, ["PL.REV_OPS", "PL.OTHER_INC"], is_total=True),
    H("PL.MATERIALS", "Cost of materials consumed", 1, ["PL.EXP.MATERIALS"]),
    H("PL.PURCHASES", "Purchases of stock-in-trade", 1, ["PL.EXP.PURCHASES"]),
    LineDef("PL.INV_CHANGE", "Changes in inventories", 1, "special", note="INVENTORIES"),
    H("PL.EMPLOYEE", "Employee benefits expense", 1, ["PL.EXP.EMPLOYEE"], "EMPLOYEE"),
    H("PL.PARTNER_REM", "Partners' remuneration", 1, ["PL.EXP.PARTNER_REMUNERATION"], "EMPLOYEE"),
    H("PL.FINANCE", "Finance costs", 1, ["PL.EXP.FINANCE"], "FINANCE"),
    H("PL.DEPRECIATION", "Depreciation and amortisation expense", 1, ["PL.EXP.DEPRECIATION"], "PPE"),
    H("PL.OTHER_EXP", "Other expenses", 1, ["PL.EXP.OTHER"], "OTHER_EXPENSES"),
    S("PL.TOTAL_EXP", "Total expenses", 0, ["PL.MATERIALS", "PL.PURCHASES", "PL.INV_CHANGE", "PL.EMPLOYEE", "PL.PARTNER_REM", "PL.FINANCE", "PL.DEPRECIATION", "PL.OTHER_EXP"],
      is_total=True),
    S("PL.PBT_BEFORE", "Profit / (loss) before exceptional, extraordinary and prior period items and tax", 0, ["PL.TOTAL_INC"], minus=["PL.TOTAL_EXP"], is_total=True),
    H("PL.EXCEPTIONAL", "Exceptional items", 1, ["PL.EXCEPTIONAL"]),
    H("PL.EXTRAORDINARY", "Extraordinary items", 1, ["PL.EXTRAORDINARY"]),
    H("PL.PRIOR_PERIOD", "Prior period items", 1, ["PL.PRIOR_PERIOD"]),
    S("PL.PBT", "Profit / (loss) before tax", 0, ["PL.PBT_BEFORE"], minus=["PL.EXCEPTIONAL", "PL.EXTRAORDINARY", "PL.PRIOR_PERIOD"], is_total=True),
    H("PL.TAX", "Tax expense", 1, ["PL.TAX"]),
    S("PL.PAT", "Profit / (loss) for the year", 0, ["PL.PBT"], minus=["PL.TAX"], is_total=True),
)

# presented heads that are not mappable heads of the taxonomy
INV_CHANGE_HEAD = "PL.EXP.INV_CHANGE"
UNMAPPED = "UNMAPPED"

# M5 section 6.6 pairs: (non-current head, current head); the fixed-deposit sub-head moves between cash/bank and other non-current assets
MATURITY_PAIRS = (("BS.NCL.BORROWINGS", "BS.CL.BORROWINGS"), ("BS.NCA.LOANS_ADVANCES", "BS.CA.LOANS_ADVANCES"), ("BS.NCA.INVESTMENTS", "BS.CA.INVESTMENTS"))
FD_SUBHEAD, FD_NON_CURRENT_HEAD, FD_CURRENT_HEAD = "BS.CA.CASH_BANK.FD", "BS.NCA.OTHER", "BS.CA.CASH_BANK"
