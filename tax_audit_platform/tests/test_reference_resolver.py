"""Pure tests for hierarchy ordering / nature inheritance / reference maps (no database)."""
import uuid

from app.ingestion.reference_resolver import (
    CYCLE,
    MISSING_PARENT,
    PARENT_FAILED,
    ReferenceMaps,
    inherit_nature,
    order_hierarchy,
)


def test_parents_precede_children_regardless_of_input_order():
    parents = {"c": "b", "b": "a", "a": None, "x": None}
    ordered, errors = order_hierarchy(parents)
    assert errors == {}
    assert ordered.index("a") < ordered.index("b") < ordered.index("c")


def test_missing_parent_marks_node_and_descendants():
    parents = {"child": "orphan", "grandchild": "child", "ok": None}
    ordered, errors = order_hierarchy(parents)
    assert ordered == ["ok"]
    assert errors == {"child": MISSING_PARENT, "grandchild": PARENT_FAILED}


def test_cycle_detected_and_tail_flagged():
    parents = {"a": "b", "b": "c", "c": "a", "tail": "a", "root": None}
    ordered, errors = order_hierarchy(parents)
    assert ordered == ["root"]
    assert errors["a"] == errors["b"] == errors["c"] == CYCLE
    assert errors["tail"] == PARENT_FAILED


def test_self_parent_is_a_cycle():
    _, errors = order_hierarchy({"a": "a"})
    assert errors == {"a": CYCLE}


def test_deterministic():
    parents = {k: None for k in "zyxw"}
    assert order_hierarchy(parents)[0] == order_hierarchy(dict(reversed(parents.items())))[0]


def test_inherit_nature_walks_up():
    parents = {"debtors": "current assets", "current assets": None}
    own = {"current assets": "asset"}
    assert inherit_nature("debtors", parents, own) == "asset"
    assert inherit_nature("current assets", parents, own) == "asset"
    assert inherit_nature("debtors", parents, {}) is None


def test_reference_maps_use_normalised_names():
    maps = ReferenceMaps()
    uid = uuid.uuid4()
    maps.ledgers["café supplies"] = uid
    assert maps.ledger("  Café SUPPLIES ") == uid
    assert maps.ledger("") is None and maps.ledger(None) is None
    assert maps.ledger("unknown") is None
