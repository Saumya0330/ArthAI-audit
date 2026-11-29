"""Notes to the financial statements (M8 sections 3, 6.3). Builders turn the PRESENTED ledgers into note tables:
``{columns: [...], rows: [[...]]}`` with money as strings. Suppression by entity level comes from ``rules/fs/notes.yaml`` (empty until the CA
reviewer fills the exemptions in)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from app.m8.engine import ZERO, Placed, Presented, head_sign

NOTES_FILE = Path(__file__).resolve().parents[2] / "rules" / "fs" / "notes.yaml"
MONEY_COLS = ["Ledger", "Current year", "Previous year"]


@dataclass(frozen=True)
class NoteDef:
    code: str
    title: str
    builder: str
    heads: tuple[str, ...]
    exempt_levels: tuple[str, ...]
    gn_ref: str


def load_note_defs(path: Path = NOTES_FILE) -> list[NoteDef]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [NoteDef(n["code"], n["title"], n["builder"], tuple(n["heads"]), tuple(n.get("exempt_levels") or ()), n.get("gn_ref", "")) for n in raw.get("notes", [])]


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def _per_ledger(placed: list[Placed], heads: set[str], info) -> dict[str, tuple[str, Decimal]]:
    out: dict[str, tuple[str, Decimal]] = {}
    for p in placed:
        if p.head in heads:
            amount = head_sign(p.head, info) * p.net
            name, total = out.get(p.led.key, (p.led.name, ZERO))
            out[p.led.key] = (name, total + amount)
    return out


def _generic_rows(nd: NoteDef, cur: Presented, prev: Presented | None, info) -> list[list[Any]]:
    now = _per_ledger(cur.placed, set(nd.heads), info)
    before = _per_ledger(prev.placed, set(nd.heads), info) if prev else {}
    rows = []
    for key in sorted(set(now) | set(before), key=lambda k: (now.get(k) or before.get(k))[0].lower()):
        name = (now.get(key) or before.get(key))[0]
        rows.append([name, _s(now.get(key, (name, ZERO))[1]), _s(before.get(key, (name, ZERO))[1]) if prev else None])
    return rows


def build_note(nd: NoteDef, cur: Presented, prev: Presented | None, info, ctx: dict[str, Any]) -> dict[str, Any]:
    """The content of one note; ``ctx`` carries members, appropriation mode, stock facts and the PAT."""
    rows = _generic_rows(nd, cur, prev, info)
    content: dict[str, Any] = {"columns": list(MONEY_COLS), "rows": rows}
    if nd.builder == "trade_payables":
        content = {"columns": ["Item", "Current year", "Previous year"], "rows": [
            ["(i) Micro and small enterprises", _s(-cur.mse_net), _s(-prev.mse_net) if prev else None],
            ["(ii) Others", _s(-cur.others_net), _s(-prev.others_net) if prev else None]] + rows,
            "unknown_status": cur.mse_unknown}
    elif nd.builder == "ppe":
        content["basis"] = "As per books: opening, additions, deductions and depreciation by block are not derived by this module."
    elif nd.builder == "inventories":
        content["stock"] = ctx["stock"]
    elif nd.builder == "capital":
        content["partners"] = capital_by_member(cur, info, ctx)
        content["appropriation"] = ctx["appropriation"]
    elif nd.builder == "auditor":
        content = {"columns": list(MONEY_COLS), "rows": [r for r in rows if r[0] in ctx.get("auditor_ledgers", set())]}
    return content


def capital_by_member(cur: Presented, info, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per member: the capital / current / drawings ledgers mapped to the member, opening to closing."""
    by_member: dict[str, dict[str, Any]] = {}
    for p in cur.placed:
        if p.head in ("BS.OF.CAPITAL", "BS.OF.CURRENT", "BS.OF.RESERVES", "EQ.DRAWINGS"):
            who = str(p.led.member_id) if p.led.member_id else "(not linked to a partner)"
            row = by_member.setdefault(who, {"member_id": p.led.member_id and str(p.led.member_id), "ledgers": [], "opening": ZERO, "closing": ZERO})
            row["ledgers"].append(p.led.name)
            row["opening"] += -p.led.opening_net
            row["closing"] += head_sign(p.head, info) * p.net
    out = []
    for r in by_member.values():
        r["name"] = ctx["member_names"].get(r["member_id"], r["member_id"] or "(not linked to a partner)")
        r["movement"] = r["closing"] - r["opening"]
        out.append({**r, "opening": str(r["opening"]), "closing": str(r["closing"]), "movement": str(r["movement"])})
    return sorted(out, key=lambda r: r["name"])


def appropriation(pat: Decimal, mode: str, members: list[dict[str, Any]]) -> dict[str, Any]:
    """Profit shared by the deed ratio when the books do not carry the transfer; labelled as NOT booked."""
    if mode != "by_ratio":
        return {"mode": "as_booked", "rows": [], "total_ratio": None}
    rows = [{"name": m["name"], "ratio": str(Decimal(str(m["profit_share_pct"]))), "amount": str((pat * Decimal(str(m["profit_share_pct"])) / 100).quantize(Decimal("0.01")))}
            for m in members if m.get("profit_share_pct") is not None]
    total = sum((Decimal(r["ratio"]) for r in rows), ZERO)
    return {"mode": "by_ratio", "label": "Allocation by the profit-sharing ratio; NOT booked in the accounts", "rows": rows, "total_ratio": str(total)}
