"""Parameter freezing and the resolver (pure; uses lightweight stand-ins for ORM rows)."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.audit.canon import digest
from app.audit.resolver import (
    ParamNotDefined, ParamResolver, ParamScopeError, UndeclaredParam, freeze_params,
)

PACK = uuid4()
FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)


def row(key, type_, scope, value, frm, to=None, pack=PACK, cites=("SA500",), verify="unverified"):
    return SimpleNamespace(key=key, type=type_, scope=scope, value=value, effective_from=frm, effective_to=to,
                           citations=list(cites), verify_status=verify, rule_pack_id=pack)


ROWS = [
    row("a.limit", "money", "fy", "10000000.00", date(2024, 4, 1)),
    row("a.pct", "percent", "fy", "5.0000", date(2025, 4, 1)),
    row("a.due", "date", "fy", "2026-09-30", date(2025, 4, 1)),
    row("a.count", "integer", "fy", 7, date(2025, 4, 1)),
    row("t.rate", "percent", "transaction_date", "1.0000", date(2025, 4, 1), date(2025, 9, 30)),
    row("t.rate", "percent", "transaction_date", "2.0000", date(2025, 10, 1)),
    row("old.key", "money", "fy", "1.00", date(2020, 4, 1), date(2024, 3, 31)),  # outside the FY window
    row("future.key", "money", "fy", "1.00", date(2026, 4, 1)),  # starts after the FY
    row("gap.key", "money", "transaction_date", "9.00", date(2025, 4, 1), date(2025, 6, 30)),
]


def resolver(**kw):
    frozen = freeze_params(ROWS, [{"pack_id": "t", "version": "1"}], FY_START, FY_END)
    return ParamResolver(frozen, FY_END, **kw), frozen


def test_freeze_keeps_only_windows_touching_the_fy():
    _, frozen = resolver()
    assert set(frozen["params"]) == {"a.limit", "a.pct", "a.due", "a.count", "t.rate", "gap.key"}
    assert len(frozen["params"]["t.rate"]["windows"]) == 2
    assert frozen["packs"] == [{"pack_id": "t", "version": "1"}]


def test_fy_scope_typed_values():
    r, _ = resolver()
    assert r.get("a.limit") == Decimal("10000000.00") and isinstance(r.get("a.limit"), Decimal)
    assert r.get("a.pct") == Decimal("5.0000")
    assert r.get("a.due") == date(2026, 9, 30)
    assert r.get("a.count") == 7 and isinstance(r.get("a.count"), int)


def test_transaction_date_scope_follows_windows():
    r, _ = resolver()
    assert r.get_on("t.rate", date(2025, 9, 30)) == Decimal("1.0000")
    assert r.get_on("t.rate", date(2025, 10, 1)) == Decimal("2.0000")
    assert r.get_on("t.rate", date(2026, 3, 31)) == Decimal("2.0000")


def test_scope_mismatch_raises():
    r, _ = resolver()
    with pytest.raises(ParamScopeError, match="get_on"):
        r.get("t.rate")
    with pytest.raises(ParamScopeError, match="get\\("):
        r.get_on("a.limit", date(2025, 5, 1))


def test_date_in_a_gap_and_unknown_key_raise():
    r, _ = resolver()
    with pytest.raises(ParamNotDefined, match="no value effective"):
        r.get_on("gap.key", date(2025, 7, 1))
    with pytest.raises(ParamNotDefined, match="not in the pinned"):
        r.get("nope")


def test_undeclared_access_raises_and_declared_works():
    r, _ = resolver()
    limited = r.restricted(["a.limit"])
    assert limited.get("a.limit") == Decimal("10000000.00")
    with pytest.raises(UndeclaredParam):
        limited.get("a.pct")


def test_served_keys_are_recorded_for_findings():
    r, _ = resolver()
    r.get("a.limit")
    r.get_on("t.rate", date(2025, 5, 1))
    r.get_on("t.rate", date(2025, 11, 1))
    assert r.served == {"a.limit": "10000000.00", "t.rate": {"2025-05-01": "1.0000", "2025-11-01": "2.0000"}}


def test_frozen_structure_is_deterministic_and_digestable():
    _, a = resolver()
    frozen_b = freeze_params(list(reversed(ROWS)), [{"pack_id": "t", "version": "1"}], FY_START, FY_END)
    assert digest(a) == digest(frozen_b)  # input order does not matter
    changed = [row("a.limit", "money", "fy", "10000001.00", date(2024, 4, 1))] + ROWS[1:]
    assert digest(freeze_params(changed, [], FY_START, FY_END)) != digest(a)


def test_overlay_pack_key_collision_is_an_error():
    other = uuid4()
    with pytest.raises(Exception, match="two packs"):
        freeze_params(ROWS + [row("a.limit", "money", "fy", "1.00", date(2025, 4, 1), pack=other)], [], FY_START, FY_END)


def test_no_floats_survive_canonicalisation():
    from app.audit.canon import canonical_json

    with pytest.raises(TypeError, match="float"):
        canonical_json({"x": 0.1})
    assert canonical_json({"d": Decimal("1.50"), "t": date(2026, 1, 2)}) == '{"d":"1.50","t":"2026-01-02"}'
