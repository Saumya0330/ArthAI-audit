"""Journal-entry attributes, scoring and analytics (M7 sections 6.1 - 6.4). PURE: books and settings in, results out.

Every voucher is a journal entry in Tally. The attributes are the characteristics SA 240 describes as typical of inappropriate
entries; the score is the NUMBER of attributes (unweighted in v1). Nothing here concludes that an entry is improper.

Attributes that cannot be computed from the export (no user names, no timestamps, no creation ids) are reported in ``notes``
instead of being silently skipped.
"""
from __future__ import annotations

import math
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.m6 import helpers
from app.m6.helpers import Books, Voucher
from app.m7.defaults import Combination

ZERO = Decimal("0")
ATTRIBUTES = ("MANUAL", "PERIOD_END", "POST_CLOSING", "HIGH_VALUE", "ROUND", "ENDING_DIGITS", "NO_NARRATION", "UNUSUAL_COMBINATION", "RARE_PAIR",
              "SELDOM_USED", "RARE_USER", "HOLIDAY", "ALTERED", "REVERSED", "RELATED_PARTY", "REVENUE_OR_CASH_VIA_JOURNAL")
JOURNAL_TYPES = ("Journal", "Reversing Journal")
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
RARE_PAIR_MAX = 2  # M7 section 6.2: a ledger-head pair in at most two vouchers
# [VERIFY] names of voucher fields that may carry creation / edit date-times in a Tally export (searched in ``voucher.attrs``)
CREATED_KEYS = ("CREATEDDATETIME", "ENTEREDDATETIME", "CREATEDON")
ALTERED_KEYS = ("ALTEREDDATETIME", "LASTALTEREDDATETIME", "ALTEREDON")
# Benford (Nigrini): expected first-digit shares log10(1 + 1/d); MAD above 0.015 is non-conformity (literature constants, not law)
BENFORD_MAD_LIMIT = 0.015
EXPECTED_SHARE = 3  # M7.JET.ENDING_DIGITS_CLUSTER: a group's share above 3x the population's share (framework constant)
ENDING_MIN_GROUP = 10  # default of the input m7.cluster_min_lines (the plan gives no floor; the CA reviewer agreed to 10 as a tunable default)
TAX_LEG_PREFIXES = ("gst_", "tds_", "tcs_")  # tag prefixes of statutory split legs, left out when forming ledger-head pairs


@dataclass(frozen=True)
class JetConfig:
    fy_start: date
    fy_end: date
    period_end_days: int = 7
    books_close_date: date | None = None
    high_value: Decimal = Decimal("500000.00")
    score_threshold: int = 3
    seldom_max_entries: int = 3
    rare_user_max_share_pct: Decimal = Decimal("5.0000")
    reversal_window_days: int = 15
    benford_min_population: int = 300
    cluster_min_lines: int = ENDING_MIN_GROUP
    authorised_users: frozenset[str] = frozenset()
    round_multiple: Decimal = Decimal("1000.00")
    round_min: Decimal = Decimal("50000.00")
    generic_phrases: frozenset[str] = frozenset()
    weekly_offs: frozenset[str] = frozenset({"SUN"})
    holidays: dict[date, str] = field(default_factory=dict)

    @property
    def close(self) -> date:
        return self.books_close_date or self.fy_end


@dataclass
class Analysis:
    attributes: dict[uuid.UUID, list[str]]
    vouchers: dict[uuid.UUID, Voucher]
    combinations: dict[str, list[Voucher]]
    reversals: dict[uuid.UUID, Voucher]  # original voucher id -> the voucher that reverses it
    seldom: dict[str, tuple[Any, int, list[Voucher]]]  # ledger key -> (ledger, entries, vouchers)
    user_counts: dict[str, int]
    rare_users: dict[str, Decimal]  # user -> share of entries (%), rare ones only
    unauthorised_journal_users: dict[str, list[Voucher]]
    benford: dict[str, dict[str, Any]]
    ending_clusters: list[dict[str, Any]]
    notes: list[str]
    counts: dict[str, int]
    post_closing_method: str | None

    def score(self, vid: uuid.UUID) -> int:
        return len(self.attributes.get(vid, ()))


# ----------------------------------------------------------------------------------- small pure helpers
def ending_digit_pattern(amount: Decimal) -> bool:
    """Whole-rupee amounts of four or more digits that end in 999 (so also 9,999) or repeat one digit (77,777).
    Amounts with paise are not treated as patterns."""
    if amount != amount.to_integral_value() or amount <= 0:
        return False
    digits = str(int(amount))
    return len(digits) >= 4 and (digits.endswith("999") or len(set(digits)) == 1)


def first_digit(amount: Decimal) -> int | None:
    t = format(abs(amount), "f").replace(".", "").lstrip("0")
    return int(t[0]) if t else None


def benford_expected(d: int) -> float:
    return math.log10(1 + 1 / d)


def benford_table(amounts: list[Decimal]) -> dict[str, Any]:
    """Observed vs expected first-digit shares, MAD and the most over-represented digit."""
    digits = [d for d in (first_digit(a) for a in amounts) if d]
    n = len(digits)
    counts = Counter(digits)
    rows = []
    for d in range(1, 10):
        observed = counts[d] / n if n else 0.0
        rows.append({"digit": d, "count": counts[d], "observed": f"{observed:.6f}", "expected": f"{benford_expected(d):.6f}"})
    mad = sum(abs(float(r["observed"]) - float(r["expected"])) for r in rows) / 9 if n else 0.0
    over = max(range(1, 10), key=lambda d: (float(rows[d - 1]["observed"]) - float(rows[d - 1]["expected"]), -d)) if n else None
    return {"lines": n, "digits": rows, "mad": f"{mad:.6f}", "conforms": mad <= BENFORD_MAD_LIMIT, "most_over_represented_digit": over}


def parse_timestamp(value: Any) -> datetime | None:
    """Tolerant parse of ISO or Tally-style stamps (``20250331``, ``20250331 18:05:00``, ``2025-03-31T18:05:00``)."""
    if not value:
        return None
    t = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y%m%d %H:%M:%S", "%Y%m%d%H%M%S", "%Y%m%d", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def _stamp(v: Voucher, keys: tuple[str, ...]) -> datetime | None:
    for k in keys:
        got = parse_timestamp((v.attrs or {}).get(k))
        if got:
            return got
    return None


def selector_pair_matches(combo: Combination, v: Voucher) -> bool:
    deb = [l for l in v.lines if l.debit > 0 and combo.debit.matches(l.ledger.head, l.ledger.tags)]
    cre = [l for l in v.lines if l.credit > 0 and combo.credit.matches(l.ledger.head, l.ledger.tags)]
    return bool(deb and cre)


def reversal_signature(v: Voucher, *, flip: bool) -> tuple:
    return tuple(sorted((str(l.ledger.id), l.credit if flip else l.debit, l.debit if flip else l.credit) for l in v.lines))


def find_reversals(vouchers: list[Voucher], later: list[Voucher], window_days: int) -> dict[uuid.UUID, Voucher]:
    """``{original id: reversing voucher}``: a later voucher (within the window, in or just after the year) that posts the same
    ledgers with debits and credits swapped and the same amounts. The earliest such voucher is the reversal."""
    index: dict[tuple, list[Voucher]] = defaultdict(list)
    for w in sorted(vouchers + later, key=lambda x: (x.day, x.seq)):
        index[reversal_signature(w, flip=False)].append(w)
    out: dict[uuid.UUID, Voucher] = {}
    for v in vouchers:
        sig, swapped = reversal_signature(v, flip=False), reversal_signature(v, flip=True)
        if sig == swapped:
            continue
        for w in index.get(swapped, ()):
            if w.id != v.id and v.day <= w.day <= v.day + timedelta(days=window_days) and (w.day, w.seq) > (v.day, v.seq):
                out[v.id] = w
                break
    return out


# ----------------------------------------------------------------------------------- the analysis
def analyse(books: Books, cfg: JetConfig, combos: list[Combination], later: list[Voucher], min_post_master: int | None) -> Analysis:
    vs = books.vouchers
    notes: list[str] = []
    attrs: dict[uuid.UUID, set[str]] = {v.id: set() for v in vs}
    by_id = {v.id: v for v in vs}

    def mark(v: Voucher, code: str) -> None:
        attrs[v.id].add(code)

    period_start = cfg.fy_end - timedelta(days=cfg.period_end_days - 1)
    for v in vs:
        if v.base_type in JOURNAL_TYPES:
            mark(v, "MANUAL")
        if period_start <= v.day <= cfg.fy_end:
            mark(v, "PERIOD_END")
        if max((l.amount for l in v.lines), default=ZERO) >= cfg.high_value:
            mark(v, "HIGH_VALUE")
        if any(l.amount >= cfg.round_min and cfg.round_multiple > 0 and l.amount % cfg.round_multiple == 0 for l in v.lines):
            mark(v, "ROUND")
        if any(ending_digit_pattern(l.amount) for l in v.lines):
            mark(v, "ENDING_DIGITS")
        if not (v.narration or "").strip() or helpers.narration_key(v.narration) in cfg.generic_phrases:
            mark(v, "NO_NARRATION")
        if v.day.weekday() < 7 and (WEEKDAYS[v.day.weekday()] in cfg.weekly_offs or v.day in cfg.holidays):
            mark(v, "HOLIDAY")
        if any((l.ledger.party or {}).get("related_party", {}).get("is_related") for l in v.lines):
            mark(v, "RELATED_PARTY")
        if v.base_type in JOURNAL_TYPES and any((l.credit > 0 and l.ledger.is_revenue) or l.ledger.is_cash for l in v.lines):
            mark(v, "REVENUE_OR_CASH_VIA_JOURNAL")

    # ---- unusual combinations
    combo_hits: dict[str, list[Voucher]] = {c.code: [] for c in combos}
    for v in vs:
        for c in combos:
            if selector_pair_matches(c, v):
                combo_hits[c.code].append(v)
                mark(v, "UNUSUAL_COMBINATION")

    # ---- rare ledger-head pairs
    pair_vouchers: dict[tuple[str, str], set[uuid.UUID]] = defaultdict(set)
    voucher_pairs: dict[uuid.UUID, set[tuple[str, str]]] = {}
    for v in vs:
        main = [l for l in v.lines if not any(t.startswith(TAX_LEG_PREFIXES) for t in l.ledger.tags)] or v.lines  # GST / TDS split legs do not form pairs
        dh = {l.ledger.head or "UNMAPPED" for l in main if l.debit > 0}
        ch = {l.ledger.head or "UNMAPPED" for l in main if l.credit > 0}
        voucher_pairs[v.id] = {(d, c) for d in dh for c in ch}
        for p in voucher_pairs[v.id]:
            pair_vouchers[p].add(v.id)
    for v in vs:
        if any(len(pair_vouchers[p]) <= RARE_PAIR_MAX for p in voucher_pairs[v.id]):
            mark(v, "RARE_PAIR")

    # ---- seldom-used ledgers
    touched: dict[uuid.UUID, list[Voucher]] = defaultdict(list)
    for v in vs:
        for lid in {l.ledger.id for l in v.lines}:
            touched[lid].append(v)
    seldom: dict[str, tuple[Any, int, list[Voucher]]] = {}
    for lid, tv in touched.items():
        if len(tv) <= cfg.seldom_max_entries:
            led = books.ledgers[lid]
            seldom[led.key] = (led, len(tv), tv)
            for v in tv:
                mark(v, "SELDOM_USED")

    # ---- users
    user_counts = Counter(v.entered_by for v in vs if v.entered_by)
    rare_users: dict[str, Decimal] = {}
    unauthorised: dict[str, list[Voucher]] = defaultdict(list)
    if not user_counts:
        notes.append("RARE_USER not computable: the export carries no user names (ENTEREDBY / ALTEREDBY).")
    else:
        total = sum(user_counts.values())
        for user, n in sorted(user_counts.items()):
            share = (Decimal(n) * 100 / Decimal(total)).quantize(Decimal("0.0001"))
            if share <= cfg.rare_user_max_share_pct:
                rare_users[user] = share
        authorised = {u.casefold() for u in cfg.authorised_users}
        for v in vs:
            if not v.entered_by:
                continue
            if v.entered_by in rare_users:
                mark(v, "RARE_USER")
            if authorised and v.base_type in JOURNAL_TYPES and v.entered_by.casefold() not in authorised:
                mark(v, "RARE_USER")
                unauthorised[v.entered_by].append(v)
        if sum(1 for v in vs if not v.entered_by):
            notes.append(f"RARE_USER: {sum(1 for v in vs if not v.entered_by)} voucher(s) have no user name and could not be attributed.")

    # ---- altered later (M6 logic)
    counts, threshold, n_ids = helpers.altered_later(vs)
    if n_ids == 0:
        notes.append("ALTERED not computable: no voucher has both a numeric MASTERID and an ALTERID.")
    else:
        for vid, later_n in counts.items():
            if later_n >= threshold:
                mark(by_id[vid], "ALTERED")
        if n_ids < len(vs):
            notes.append(f"ALTERED: {len(vs) - n_ids} voucher(s) without numeric ids were left out.")

    # ---- reversals
    reversals = find_reversals(vs, later, cfg.reversal_window_days)
    for vid in reversals:
        mark(by_id[vid], "REVERSED")

    # ---- post-closing
    method = None
    stamped = [v for v in vs if _stamp(v, CREATED_KEYS) or _stamp(v, ALTERED_KEYS)]
    if stamped:
        method = "timestamp"
        for v in stamped:
            if any(t and t.date() > cfg.close for t in (_stamp(v, CREATED_KEYS), _stamp(v, ALTERED_KEYS))):
                mark(v, "POST_CLOSING")
        notes.append(f"POST_CLOSING computed from voucher date-times for {len(stamped)} voucher(s); the others have none.")
    elif min_post_master is not None and any(helpers.numeric_master(v) is not None for v in vs):
        method = "master_id_proxy"
        for v in vs:
            m = helpers.numeric_master(v)
            if m is not None and m > min_post_master:
                mark(v, "POST_CLOSING")
        notes.append("POST_CLOSING via the creation-sequence proxy: the voucher was created after the first voucher dated after the year end "
                     "(vouchers dated after the year end exist in the export; the MASTERID order is assumed to be the creation order [VERIFY]).")
    else:
        notes.append("POST_CLOSING not computable: the export has no voucher date-times, and either no voucher dated after the year end or no numeric MASTERID. This is a data limitation, NOT evidence that nothing was posted after closing: inspect the Tally Edit Log or the vouching dates.")

    ordered = {v.id: [a for a in ATTRIBUTES if a in attrs[v.id]] for v in vs}
    counts_by_attr = {a: sum(1 for x in ordered.values() if a in x) for a in ATTRIBUTES}

    # ---- Benford per head
    per_head: dict[str, list[tuple[Decimal, Voucher]]] = defaultdict(list)
    for v in vs:
        for l in v.lines:
            if l.ledger.head and l.amount > 0:
                per_head[l.ledger.head].append((l.amount, v))
    benford: dict[str, dict[str, Any]] = {}
    for head in sorted(per_head):
        items = per_head[head]
        if len(items) < cfg.benford_min_population:
            benford[head] = {"skipped": True, "lines": len(items), "minimum": cfg.benford_min_population}
            continue
        table = benford_table([a for a, _v in items])
        digit = table["most_over_represented_digit"]
        table["voucher_keys"] = sorted({v.key for a, v in items if first_digit(a) == digit})
        benford[head] = table

    # ---- ending-digit / round clustering (per user and per head, on lines)
    flagged_line = lambda l: ending_digit_pattern(l.amount) or (  # noqa: E731
        cfg.round_multiple > 0 and l.amount >= cfg.round_min and l.amount % cfg.round_multiple == 0)
    all_lines = [(v, l) for v in vs for l in v.lines if l.amount > 0]
    pop_share = (sum(1 for _v, l in all_lines if flagged_line(l)) / len(all_lines)) if all_lines else 0.0
    clusters: list[dict[str, Any]] = []
    if pop_share > 0:
        for kind, keyf in (("user", lambda v, l: v.entered_by), ("head", lambda v, l: l.ledger.head)):
            groups: dict[str, list[tuple[Voucher, Any]]] = defaultdict(list)
            for v, l in all_lines:
                key = keyf(v, l)
                if key:
                    groups[key].append((v, l))
            for key in sorted(groups):
                g = groups[key]
                hits = [(v, l) for v, l in g if flagged_line(l)]
                if len(g) >= cfg.cluster_min_lines and hits and len(hits) / len(g) > EXPECTED_SHARE * pop_share:
                    clusters.append({"kind": kind, "key": key, "lines": len(g), "flagged": len(hits), "share": f"{len(hits) / len(g):.4f}",
                                     "population_share": f"{pop_share:.4f}", "amount": sum((l.amount for _v, l in hits), ZERO),
                                     "voucher_keys": sorted({v.key for v, _l in hits})})

    return Analysis(ordered, by_id, combo_hits, reversals, seldom, dict(user_counts), rare_users, dict(unauthorised), benford, clusters, notes,
                    counts_by_attr, method)
