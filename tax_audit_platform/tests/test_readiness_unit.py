"""Readiness rules as a pure function (no DB)."""
from decimal import Decimal

from app.onboarding.readiness import ReadinessFacts, evaluate, is_ready


def facts(**over):
    base = dict(
        constitution="partnership_firm", client_status="complete", client_problems=[], is_registered_12ab=None,
        gst_registration_status="registered", gstin_count=1, member_roles=["partner", "partner"],
        member_shares=[Decimal("50"), Decimal("50")],
        profile={"activity_type": "business", "audited_under_other_law": "no"},
        has_active_snapshot=True, undispositioned_warnings=0,
    )
    base.update(over)
    return ReadinessFacts(**base)


def by_key(items):
    return {i["key"]: i for i in items}


def test_fully_ready():
    items = evaluate(facts())
    assert is_ready(items) and all(i["status"] == "ok" for i in items)
    assert [i["key"] for i in items] == ["client_valid", "client_scope", "gst_status", "members", "member_shares",
                                         "profile", "snapshot_active", "warnings_dispositioned"]


def test_non_blocking_warnings_do_not_stop_the_audit():
    items = evaluate(facts(gst_registration_status="unknown", member_shares=[Decimal("60"), Decimal("30")]))
    k = by_key(items)
    assert k["gst_status"]["status"] == "warning" and k["member_shares"]["status"] == "warning"
    assert not k["gst_status"]["blocking"] and not k["member_shares"]["blocking"]
    assert is_ready(items)


def test_registered_without_gstin_warns():
    k = by_key(evaluate(facts(gstin_count=0)))
    assert k["gst_status"]["status"] == "warning" and "no GSTIN" in k["gst_status"]["message"]
    assert by_key(evaluate(facts(gst_registration_status="unregistered", gstin_count=0)))["gst_status"]["status"] == "ok"


def test_each_blocker_blocks():
    cases = {
        "client_valid": dict(client_status="legacy"),
        "client_valid ": dict(client_problems=["PAN must be 5 letters"]),
        "client_scope": dict(constitution="trust", is_registered_12ab=True, member_roles=["trustee"], member_shares=[]),
        "members": dict(member_roles=["partner"]),
        "profile": dict(profile=None),
        "profile2": dict(profile={"activity_type": "unknown", "audited_under_other_law": "no"}),
        "profile3": dict(profile={"activity_type": "business", "audited_under_other_law": "unknown"}),
        "snapshot_active": dict(has_active_snapshot=False),
        "warnings_dispositioned": dict(undispositioned_warnings=3),
    }
    for label, over in cases.items():
        items = evaluate(facts(**over))
        assert not is_ready(items), label


def test_shares_ignored_when_not_given_or_not_applicable():
    assert by_key(evaluate(facts(member_shares=[None, None])))["member_shares"]["message"] == "Profit shares not stated."
    k = by_key(evaluate(facts(constitution="huf", member_roles=["karta"], member_shares=[Decimal("10")])))
    assert k["member_shares"]["status"] == "ok" and "not applicable" in k["member_shares"]["message"]


def test_share_total_message_and_exact_decimal_sum():
    k = by_key(evaluate(facts(member_shares=[Decimal("33.3333"), Decimal("33.3333"), Decimal("33.3334")], member_roles=["partner"] * 3)))
    assert k["member_shares"]["status"] == "ok"  # exactly 100.0000, no float drift
    k = by_key(evaluate(facts(member_shares=[Decimal("50"), Decimal("40.5")])))
    assert k["member_shares"]["message"] == "Profit shares total 90.5%."


def test_non_member_constitutions_need_nothing():
    for c in ("individual", "ajp", "local_authority", "government"):
        assert by_key(evaluate(facts(constitution=c, member_roles=[], member_shares=[])))["members"]["status"] == "ok"
