"""M10 pure engine: thresholds by basis, rates, 206AA, transporters, deposits FIFO and due dates, interest months, 40(a) leads. The tables come from the shipped
pack file, so a changed rate or threshold shows up here."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from app.m10 import engine
from app.m10.engine import Deposit, EventIn, GroupOut, Params, PayeeIn

D = Decimal
PACK = Path(__file__).resolve().parents[1] / "rules" / "packs" / "it1961" / "params" / "m10.yaml"
FY_END, RETURN_DUE = date(2026, 3, 31), date(2026, 10, 31)


def _rows(entry):
    out = []
    for r in entry["values"][0]["value"]:
        row = dict(r)
        for k, v in r.items():
            if k.startswith("effective_"):
                row[k] = date.fromisoformat(v)
            elif k in ("rate_pct", "amount"):
                row[k] = D(v)
        out.append(row)
    return out


def pack_params() -> Params:
    by = {e["key"]: e for e in yaml.safe_load(PACK.read_text(encoding="utf-8"))}
    one = lambda k: D(by[k]["values"][0]["value"])  # noqa: E731
    return Params(_rows(by["tds.rates"]), _rows(by["tds.thresholds"]), [dict(r) for r in by["tds.deposit_due_rule"]["values"][0]["value"]],
                  one("tds.201_1A.not_deducted_pct_per_month"), one("tds.201_1A.not_paid_pct_per_month"), one("tds.206AA.floor_rate_pct"),
                  one("sec40a_ia.disallow_pct"), one("sec40a_i.disallow_pct"),
                  threshold_194a={"bank_post_office": one("tds.194A.threshold_bank_post_office"), "senior_citizen": one("tds.194A.threshold_senior_citizen")})


P = pack_params()


def payee(**kw):
    base = dict(key="p1", name="Payee One", pan="AAAPA1234A", pan_valid=True, deductee_type="firm")
    return PayeeIn(**{**base, **kw})


def ev(i, day, base, deducted=None, kind="credit"):
    return EventIn(idx=i, voucher_id=i, voucher_key=f"v{i}", event_type=kind, day=day, base=D(base), deductions=list(deducted or []))


def run(tag, events, who=None, **kw):
    return engine.compute_group(who or payee(), tag, events, P, **{"gate_blocked": False, **kw})


def test_pack_tables_are_loaded_from_the_shipped_file():
    assert engine.rate_for(P, "194C", "", "firm", date(2025, 8, 1)) == D("2") and engine.rate_for(P, "194C", "", "individual", date(2025, 8, 1)) == D("1")
    assert engine.rate_for(P, "194J", "b", "company", date(2025, 8, 1)) == D("10") and engine.rate_for(P, "194J", "a", "company", date(2025, 8, 1)) == D("2")
    assert engine.rate_for(P, "194X", "", "firm", date(2025, 8, 1)) is None and engine.rate_for(P, "194C", "", "firm", date(2024, 3, 31)) is None  # before the rows' dates


def test_194j_aggregate_threshold_boundary():
    at = run("194J_b", [ev(1, date(2025, 5, 1), "50000.00")])
    over = run("194J_b", [ev(1, date(2025, 5, 1), "50000.01")])
    assert at.applicability == "below_threshold" and at.expected == 0
    assert over.applicability == "applicable" and over.deductible_total == D("50000.01") and over.expected == D("5000.00")


def test_194c_single_and_aggregate_with_catch_up():
    assert run("194C", [ev(1, date(2025, 5, 1), "30000.00")]).applicability == "below_threshold"
    single = run("194C", [ev(1, date(2025, 5, 1), "30000.01")])
    assert single.expected == D("600.00")  # 2 per cent of 30,000.01
    many = run("194C", [ev(i, date(2025, 4 + i, 5), "20000.00") for i in range(1, 6)] + [ev(9, date(2025, 11, 5), "1.00")])
    assert [o.deductible_base for o in many.events] == [D("20000.00")] * 5 + [D("1.00")]  # 100,000 does not exceed; the next rupee makes the whole aggregate deductible
    five = run("194C", [ev(i, date(2025, 4 + i, 5), "20000.00") for i in range(1, 6)])
    assert five.applicability == "below_threshold" and five.deductible_total == 0
    assert run("194C", [ev(1, date(2025, 5, 1), "10.00")], who=payee(deductee_type="individual")).events[0].rate_pct == D("1")


def test_194i_threshold_is_per_month_and_194q_taxes_only_the_excess():
    rent = run("194I_b", [ev(1, date(2025, 5, 3), "50000.00"), ev(2, date(2025, 6, 3), "50000.01")])
    assert [o.deductible_base for o in rent.events] == [D("0"), D("50000.01")] and rent.events[1].expected == D("5000.00")
    q_ = run("194Q", [ev(1, date(2025, 5, 3), "4000000.00"), ev(2, date(2025, 9, 3), "2000000.00")])
    assert [o.deductible_base for o in q_.events] == [D("0"), D("1000000.00")] and q_.expected == D("1000.00")  # 0.1 per cent of the excess over 50 lakh
    assert run("194Q", [ev(1, date(2025, 5, 3), "9000000.00")], buyer_test_passed=False).applicability == "not_applicable_entity"


def test_206aa_transporter_gate_and_overseas():
    nopan = run("194J_b", [ev(1, date(2025, 5, 1), "100000.00")], who=payee(pan=None, pan_valid=False))
    assert nopan.events[0].rate_pct == D("20") and nopan.expected == D("20000.00")  # max(2 x 10, 20)
    low = run("194C", [ev(1, date(2025, 5, 1), "100000.00")], who=payee(pan=None, pan_valid=False))
    assert low.events[0].rate_pct == D("20")  # max(2 x 2, 20)
    trans = run("194C", [ev(1, date(2025, 5, 1), "100000.00")], who=payee(is_transporter=True, declaration_received=True))
    assert trans.applicability == "nil_declared" and trans.expected == 0
    undeclared = run("194C", [ev(1, date(2025, 5, 1), "100000.00")], who=payee(is_transporter=True, declaration_received=False))
    assert undeclared.expected == D("2000.00")
    gated = run("194J_b", [ev(1, date(2025, 5, 1), "100000.00")], gate_blocked=True)
    assert gated.applicability == "not_applicable_entity" and gated.expected == 0
    assert run("194Q", [ev(1, date(2025, 5, 1), "9000000.00")], gate_blocked=True).applicability == "applicable"  # the individual/HUF gate does not touch 194Q
    abroad = run("195", [ev(1, date(2025, 5, 1), "100000.00")])
    assert abroad.applicability == "overseas_review" and abroad.expected == 0


def test_late_deduction_journal_attaches_to_the_oldest_shortfall_and_leftover_moves_on():
    pending = [(date(2025, 9, 5), D("1500.00"))]
    pending2 = [(date(2025, 9, 5), D("1500.00"))]
    again = run("194J_b", [ev(1, date(2025, 5, 1), "100000.00", [(date(2025, 5, 1), D("9000.00"))])], late_deductions=pending2, final=False)
    assert again.events[0].deducted == D("10000.00") and pending2 == [(date(2025, 9, 5), D("500.00"))]  # 1,000 attached, 500 left for the payee's next section
    last = run("194J_b", [ev(1, date(2025, 5, 1), "100000.00", [(date(2025, 5, 1), D("9000.00"))])], late_deductions=[(date(2025, 9, 5), D("1500.00"))])
    assert last.events[0].deducted == D("10500.00") and last.flags["allocation_estimated"] is True  # the final section keeps the rest as an excess


def test_short_and_excess_use_a_one_rupee_tolerance():
    g = run("194J_b", [ev(1, date(2025, 5, 1), "100000.00", [(date(2025, 5, 1), D("9999.00"))]), ev(2, date(2025, 6, 1), "100000.00", [(date(2025, 6, 1), D("9998.99"))]),
                       ev(3, date(2025, 7, 1), "100000.00"), ev(4, date(2025, 8, 1), "100000.00", [(date(2025, 8, 1), D("12000.00"))])])
    short, none, excess = engine.short_and_excess(g)
    assert (short, none, excess) == (D("1.01"), D("10000.00"), D("2000.00"))


def test_due_dates_months_and_fifo_deposits():
    assert engine.due_date_of(P, date(2025, 5, 20)) == date(2025, 6, 7) and engine.due_date_of(P, date(2026, 3, 10)) == date(2026, 4, 30)
    assert engine.due_date_of(P, date(2025, 12, 31)) == date(2026, 1, 7)
    mb = engine.months_between
    assert (mb(date(2025, 4, 10), date(2025, 4, 10)), mb(date(2025, 4, 10), date(2025, 4, 11)), mb(date(2025, 4, 10), date(2025, 5, 10)), mb(date(2025, 4, 10), date(2025, 5, 11))) == (0, 1, 1, 2)
    assert mb(date(2025, 4, 10), date(2026, 3, 31)) == 12 and mb(date(2025, 1, 31), date(2025, 2, 28)) == 1

    g = run("194J_b", [ev(1, date(2025, 5, 20), "100000.00", [(date(2025, 5, 20), D("10000.00"))]), ev(2, date(2025, 6, 20), "100000.00", [(date(2025, 6, 20), D("10000.00"))]),
                       ev(3, date(2026, 3, 10), "100000.00", [(date(2026, 3, 10), D("10000.00"))])])
    deposits = [Deposit(date(2025, 6, 7), D("10000.00"), "books"), Deposit(date(2025, 7, 15), D("10000.00"), "books"), Deposit(date(2026, 4, 30), D("10000.00"), "input")]
    applied = engine.allocate_deposits([g], deposits, P)
    delays = [o.parts[0]["delay_days"] for o in g.events]
    assert delays == [0, 8, 0] and [o.parts[0]["paid_on"] for o in g.events] == [date(2025, 6, 7), date(2025, 7, 15), date(2026, 4, 30)] and len(applied) == 3
    unpaid = run("194J_b", [ev(1, date(2025, 5, 20), "100000.00", [(date(2025, 5, 20), D("10000.00"))])])
    engine.allocate_deposits([unpaid], [Deposit(date(2025, 6, 1), D("4000.00"), "books")], P)
    assert unpaid.events[0].parts[0]["paid_on"] is None and unpaid.events[0].parts[0]["covered"] == D("4000.00")


def test_interest_and_the_40a_lead_are_estimates_by_default_rules():
    not_ded = run("194J_b", [ev(1, date(2025, 4, 10), "100000.00")])
    engine.allocate_deposits([not_ded], [], P)
    r = engine.interest_and_leads(not_ded, P, fy_end=FY_END, return_due=RETURN_DUE)
    assert r["interest_not_deducted"] == D("1200.00") and r["interest_not_paid"] == 0  # 10,000 x 1% x 12 months (10 Apr to 31 Mar, part month counts)
    assert r["lead_base"] == D("100000.00") and r["lead_amount"] == D("30000.00")

    late = run("194J_b", [ev(1, date(2025, 6, 20), "100000.00", [(date(2025, 6, 20), D("10000.00"))])])
    engine.allocate_deposits([late], [Deposit(date(2025, 8, 20), D("10000.00"), "books")], P)
    r = engine.interest_and_leads(late, P, fy_end=FY_END, return_due=RETURN_DUE)
    assert r["interest_not_paid"] == D("300.00") and r["lead_amount"] == 0  # due 7 Jul, paid 20 Aug: 10,000 x 1.5% x 2 months; deposited before the return due date: allowed

    after = run("194J_b", [ev(1, date(2026, 3, 20), "100000.00", [(date(2026, 3, 20), D("10000.00"))])])
    engine.allocate_deposits([after], [Deposit(date(2026, 11, 20), D("10000.00"), "input")], P)
    r = engine.interest_and_leads(after, P, fy_end=FY_END, return_due=RETURN_DUE)
    assert r["lead_base"] == D("100000.00") and r["lead_amount"] == D("30000.00")  # deposited after the return due date

    nonres = GroupOut(payee(), "195", "overseas_review", None, [])
    assert engine.interest_and_leads(nonres, P, fy_end=FY_END, return_due=RETURN_DUE)["lead_amount"] == 0


def test_194t_aggregate_per_partner_and_194a_category_thresholds():
    t = run("194T", [ev(1, date(2025, 7, 1), "20000.00")], who=payee(deductee_type="individual"))
    assert t.applicability == "below_threshold" and t.expected == 0  # the aggregate of Rs 20,000 does not exceed the threshold
    t = run("194T", [ev(1, date(2025, 7, 1), "12000.00"), ev(2, date(2025, 10, 1), "8000.01")], who=payee(deductee_type="individual"))
    assert t.applicability == "applicable" and t.deductible_total == D("20000.01") and t.expected == D("2000.00")  # 10 per cent of the whole aggregate once it crosses
    base = [ev(1, date(2025, 7, 1), "30000.00")]
    assert run("194A", base).expected == D("3000.00") and run("194A", base).flags.get("threshold_category") is None  # default threshold Rs 10,000
    assert run("194A", base, who=payee(payee_category="bank_post_office")).applicability == "below_threshold"  # Rs 50,000
    senior = run("194A", [ev(1, date(2025, 7, 1), "100000.00")], who=payee(payee_category="senior_citizen"))
    assert senior.applicability == "below_threshold" and senior.flags["threshold_category"] == "senior_citizen"
    assert run("194A", [ev(1, date(2025, 7, 1), "100000.01")], who=payee(payee_category="senior_citizen")).expected == D("10000.00")
    assert run("194A", base, who=payee(payee_category="other")).expected == D("3000.00")
