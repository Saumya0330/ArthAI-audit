"""Stage/rule registry (pure). Each test runs against an empty, restored registry."""
from datetime import date
from decimal import Decimal

import pytest

from app.audit import registry
from app.audit.context import EvidenceBuilder, FindingDraft, FrozenInputs, PopulationHelper, voucher_natural_key
from app.audit.registry import RegistryError, UnknownStage, define_stage, register_rule, register_stage
from app.audit.resolver import UndeclaredParam


@pytest.fixture(autouse=True)
def empty_registry():
    saved = registry.clear_registry_for_tests()
    yield
    registry.restore_registry(saved)


def stage(key, deps=(), **kw):
    return define_stage(key=key, module=kw.pop("module", "MX"), title=key, depends_on=deps, **kw)


def test_duplicate_stage_and_rule_ids_rejected():
    stage("a")
    with pytest.raises(RegistryError, match="duplicate stage"):
        stage("a")

    @register_rule(rule_id="X.R1", version="1.0.0", stage="a", title="t")
    async def one(ctx):
        return []

    with pytest.raises(RegistryError, match="duplicate rule_id"):
        register_rule(rule_id="X.R1", version="2.0.0", stage="a", title="again")(one)


def test_bad_rule_metadata_rejected():
    with pytest.raises(RegistryError, match="review_status"):
        register_rule(rule_id="X.A", version="1", stage="a", title="t", review_status="maybe")
    with pytest.raises(RegistryError, match="default_severity"):
        register_rule(rule_id="X.B", version="1", stage="a", title="t", default_severity="huge")


def test_topological_order_and_dependency_inclusion():
    stage("m4.tb")
    stage("m6.scrutiny", ["m4.tb"])
    stage("m11.form", ["m6.scrutiny", "m4.tb"], optional_depends_on=["m9.gst"])
    stage("m9.gst", ["m4.tb"])
    registry.validate_registry()

    assert registry.topological_order(["m11.form", "m6.scrutiny", "m4.tb"]) == ["m4.tb", "m6.scrutiny", "m11.form"]
    assert registry.with_dependencies(["m11.form"]) == ["m4.tb", "m6.scrutiny", "m11.form"]  # optional dep NOT auto-planned
    assert registry.with_dependencies(["m4.tb"]) == ["m4.tb"]
    assert registry.with_dependencies(["m9.gst", "m6.scrutiny"]) == ["m4.tb", "m6.scrutiny", "m9.gst"]


def test_cycle_detected():
    stage("a", ["b"])
    stage("b", ["c"])
    stage("c", ["a"])
    with pytest.raises(RegistryError, match="cycle"):
        registry.validate_registry()
    with pytest.raises(RegistryError, match="cycle"):
        registry.with_dependencies(["a"])


def test_dangling_references_detected():
    stage("a", ["ghost"])
    with pytest.raises(RegistryError, match="unknown stage 'ghost'"):
        registry.validate_registry()
    registry.restore_registry(({}, {}))
    stage("ok")

    @register_rule(rule_id="X.ORPHAN", version="1", stage="nowhere", title="t")
    async def orphan(ctx):
        return []

    with pytest.raises(RegistryError, match="unknown stage"):
        registry.validate_registry()


def test_unknown_stage_lookup():
    with pytest.raises(UnknownStage):
        registry.get_stage("nope")
    with pytest.raises(UnknownStage):
        registry.with_dependencies(["nope"])


def test_rules_listed_in_rule_id_order_and_filtered():
    stage("s1", module="M4")
    stage("s2", module="M6")
    for rid, st in (("B.2", "s1"), ("A.1", "s1"), ("C.3", "s2")):
        register_rule(rule_id=rid, version="1.0.0", stage=st, title=rid, params=["p.x"] if rid == "A.1" else [])(
            lambda ctx: None)
    assert [r.rule_id for r in registry.all_rules(stage="s1")] == ["A.1", "B.2"]
    assert [r.rule_id for r in registry.all_rules(module="M6")] == ["C.3"]
    assert registry.stage_param_keys("s1") == {"p.x"}
    assert registry.stage_param_keys("s2") == set()


def test_stage_requires_feed_param_and_input_keys():
    stage("s", requires={"params": ["a.b"], "inputs": ["materiality.overall"]})
    register_rule(rule_id="R.1", version="1", stage="s", title="t", params=["c.d"], inputs=["engagement.team"])(lambda c: None)
    assert registry.stage_param_keys("s") == {"a.b", "c.d"}
    assert registry.stage_input_keys("s") == {"materiality.overall", "engagement.team"}


def test_register_stage_decorator_sets_runner():
    @register_stage(key="custom", module="MZ", title="Custom")
    async def run(ctx):
        return None

    assert registry.get_stage("custom").runner is run


def test_frozen_inputs_typed_and_restricted():
    frozen = {"values": {
        "materiality.overall": {"type": "money", "value": "50000.00"},
        "flag": {"type": "boolean", "value": True},
        "doc": {"type": "file", "value": None, "file_id": "f-1"},
    }}
    inputs = FrozenInputs(frozen)
    assert inputs.get("materiality.overall") == Decimal("50000.00") and inputs.get("flag") is True
    assert inputs.get("doc") == "f-1" and inputs.get("missing", "d") == "d" and inputs.served == {"materiality.overall", "flag", "doc"}
    with pytest.raises(UndeclaredParam):
        inputs.restricted(["flag"]).get("materiality.overall")


def test_finding_draft_validation():
    ok = FindingDraft(title="t", detail="d", natural_keys=["k"], amount=Decimal("1.00"))
    ok.validate()
    for bad in (
        FindingDraft(title="t", detail="d", natural_keys=[]),
        FindingDraft(title="", detail="d", natural_keys=["k"]),
        FindingDraft(title="t", detail="d", natural_keys=["k"], severity="huge"),
        FindingDraft(title="t", detail="d", natural_keys=["k"], amount=1.5),  # float
    ):
        with pytest.raises((ValueError, TypeError)):
            bad.validate()


def test_evidence_builder_and_natural_keys():
    ev = EvidenceBuilder().voucher(id="id1", tally_guid=None, voucher_type="Payment", number="7", on=date(2025, 6, 1),
                                   debit=Decimal("10.50"), narration="x" * 500, amount=Decimal("10.50"))
    assert ev.natural_key == "voucher:Payment|7|2025-06-01"
    assert len(ev.display["narration"]) == 200 and ev.display["debit"] == "10.50" and ev.display["date"] == "2025-06-01"
    assert voucher_natural_key("G-1", "Payment", "7", date(2025, 6, 1)) == "voucher:G-1"
    with pytest.raises(ValueError):
        EvidenceBuilder().make("bogus", None)
    with pytest.raises(TypeError):
        EvidenceBuilder().make("voucher", None, amount=1.5)


def test_standard_population_excludes_cancelled_and_optional():
    p = PopulationHelper("snap")
    sql = p.standard_vouchers("x")
    assert "x.in_period = true" in sql and "is_cancelled = false" in sql and "is_optional = false" in sql
    assert p.params == {"snapshot_id": "snap"}
