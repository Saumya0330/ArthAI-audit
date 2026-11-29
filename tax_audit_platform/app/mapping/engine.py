"""Auto-map engine (M5 section 6.2). PURE and deterministic: the same inputs give the same draft,
whatever the input order (ledgers are processed sorted by key; rules by priority then rule id).

Order of steps for one ledger; the FIRST step that sets a head decides head, sub-head, provenance, rule id
and confidence, while tags (and party attributes) accumulate from later steps without breaking an
exclusive group (the earlier tag wins and the skipped one is written to the note):

 1. carry-forward  - last year's approved entry (terminal: copied as it was)
 2. member         - the ledger is a partner's / proprietor's capital ledger (terminal)
 3. name rules     - the first matching rule by priority, constrained to the ledger's group nature
 4. group map      - the rule of the NEAREST ancestor group
 5. party rules    - party attributes for debtor / creditor ledgers (party_rule groups)
 6. nothing        - unmapped (``head_code = None``)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.mapping import text
from app.mapping.party import autofill_party

REVIEW_CONFIDENCE = Decimal("0.75")  # framework constant: below this an entry needs review
CARRY_CONFIDENCE = Decimal("0.95")
MEMBER_CONFIDENCE = Decimal("0.95")
ZERO = Decimal("0")


@dataclass(frozen=True)
class LedgerFacts:
    key: str  # name_key
    name: str
    group_keys: tuple[str, ...]  # name keys of the ledger's group, then its parent, ... (nearest first)
    group_path: str
    nature: str | None  # group nature: asset | liability | income | expense
    pan: str | None = None
    gstin: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    priority: int
    match: dict[str, Any]
    set_head: str | None
    set_subhead: str | None
    add_tags: tuple[str, ...]
    party_rule: bool
    unmapped: bool
    confidence: Decimal
    needs_review: bool

    @property
    def is_name_rule(self) -> bool:
        return bool(self.match.get("name_any") or self.match.get("name_regex"))


@dataclass(frozen=True)
class TagSpec:
    code: str
    exclusive_group: str | None


@dataclass(frozen=True)
class MemberFacts:
    id: Any
    name: str
    pan: str | None
    capital_ledger_key: str | None


@dataclass(frozen=True)
class CarryRecord:
    """Last year's approved entry for this ledger (found by name key or via ``prior_year.ledger_links``)."""

    head_code: str | None
    subhead_code: str | None
    tags: tuple[str, ...]
    party: dict[str, Any] | None
    classification_basis: str | None
    group_path: str | None


@dataclass
class DraftEntry:
    ledger_key: str
    ledger_name: str
    head_code: str | None = None
    subhead_code: str | None = None
    tags: list[str] = field(default_factory=list)
    party: dict[str, Any] | None = None
    member_id: Any = None
    classification_basis: str | None = None
    provenance: str = "group_rule"
    rule_id: str | None = None
    confidence: Decimal = ZERO
    needs_review: bool = True
    note: str | None = None


# ----------------------------------------------------------------------------------- matching
def rule_matches(rule: RuleSpec, ledger: LedgerFacts, name_tokens: list[str]) -> bool:
    m = rule.match
    if m.get("group_nature") and ledger.nature not in m["group_nature"]:
        return False
    if m.get("group_subtree") and not set(m["group_subtree"]) & set(ledger.group_keys):
        return False
    if m.get("name_any") and not text.has_any(name_tokens, m["name_any"]):
        return False
    if m.get("and_name_any") and not text.has_any(name_tokens, m["and_name_any"]):
        return False
    if m.get("not_name_any") and text.has_any(name_tokens, m["not_name_any"]):
        return False
    if m.get("name_regex"):
        import re

        if not re.search(m["name_regex"], " ".join(name_tokens)):
            return False
    return True


def _group_distance(rule: RuleSpec, ledger: LedgerFacts) -> int:
    """Index of the nearest ancestor group named by the rule (0 = the ledger's own group)."""
    wanted = set(rule.match.get("group_subtree") or [])
    for i, key in enumerate(ledger.group_keys):
        if key in wanted:
            return i
    return len(ledger.group_keys) + 1


def pick_name_rule(rules: list[RuleSpec], ledger: LedgerFacts, name_tokens: list[str]) -> RuleSpec | None:
    for r in sorted((r for r in rules if r.is_name_rule), key=lambda r: (r.priority, r.rule_id)):
        if rule_matches(r, ledger, name_tokens):
            return r
    return None


def pick_group_rule(rules: list[RuleSpec], ledger: LedgerFacts, name_tokens: list[str]) -> RuleSpec | None:
    hits = [r for r in rules if not r.is_name_rule and rule_matches(r, ledger, name_tokens)]
    return min(hits, key=lambda r: (_group_distance(r, ledger), r.priority, r.rule_id), default=None)


# ----------------------------------------------------------------------------------- one ledger
class _TagBag:
    """Tags in arrival order; a tag whose exclusive group is taken is skipped and remembered."""

    def __init__(self, tags: dict[str, TagSpec]):
        self._specs = tags
        self.codes: list[str] = []
        self.skipped: list[str] = []

    def add(self, code: str, source: str, *, default: bool = False) -> None:
        """``default=True`` marks a group-level default tag: yielding to a specific rule is by design and not noted."""
        if code in self.codes:
            return
        spec = self._specs.get(code)
        group = spec.exclusive_group if spec else None
        if group:
            holder = next((c for c in self.codes if self._specs.get(c) and self._specs[c].exclusive_group == group), None)
            if holder:
                if not default:
                    self.skipped.append(f"tag '{code}' from {source} skipped: '{holder}' already set")
                return
        self.codes.append(code)


def map_ledger(
    ledger: LedgerFacts, rules: list[RuleSpec], tags: dict[str, TagSpec], members: list[MemberFacts],
    carry: CarryRecord | None = None,
) -> DraftEntry:
    entry = DraftEntry(ledger_key=ledger.key, ledger_name=ledger.name)

    # 1. carry-forward (terminal)
    if carry is not None and carry.head_code is not None:
        entry.head_code, entry.subhead_code = carry.head_code, carry.subhead_code
        entry.tags, entry.party, entry.classification_basis = list(carry.tags), carry.party, carry.classification_basis
        entry.provenance, entry.confidence = "carry_forward", CARRY_CONFIDENCE
        entry.needs_review = carry.group_path is not None and carry.group_path != ledger.group_path
        if entry.needs_review:
            entry.note = f"Group changed since last year ({carry.group_path} -> {ledger.group_path}); please re-confirm."
        return entry

    # 2. members (terminal)
    for member in sorted(members, key=lambda m: str(m.id)):
        if member.capital_ledger_key and member.capital_ledger_key == ledger.key:
            current = "current" in text.tokens(ledger.name)
            entry.head_code = "BS.OF.CURRENT" if current else "BS.OF.CAPITAL"
            entry.tags = ["partner_current" if current else "partner_capital"]
            entry.member_id, entry.provenance, entry.confidence, entry.needs_review = member.id, "member", MEMBER_CONFIDENCE, False
            return entry

    name_tokens = text.tokens(ledger.name)
    bag = _TagBag(tags)
    decided = False
    group_rule = pick_group_rule(rules, ledger, name_tokens)

    # 3. name rules
    name_rule = pick_name_rule(rules, ledger, name_tokens)
    if name_rule is not None:
        entry.head_code, entry.subhead_code = name_rule.set_head, name_rule.set_subhead
        entry.provenance, entry.rule_id, entry.confidence = "name_rule", name_rule.rule_id, name_rule.confidence
        entry.needs_review = name_rule.needs_review
        for t in name_rule.add_tags:
            bag.add(t, name_rule.rule_id)
        decided = True

    decided_by_name = name_rule is not None
    # 4. group map (head only if no name rule decided; tags always accumulate)
    if group_rule is not None:
        if not decided:
            decided = True
            entry.provenance, entry.rule_id, entry.confidence = "group_rule", group_rule.rule_id, group_rule.confidence
            entry.needs_review = group_rule.needs_review
            if not group_rule.unmapped:
                entry.head_code, entry.subhead_code = group_rule.set_head, group_rule.set_subhead
        for t in group_rule.add_tags:
            bag.add(t, group_rule.rule_id, default=decided_by_name)

    # 5. party rules (attributes only; the head came from the group map or a name rule)
    if group_rule is not None and group_rule.party_rule:
        side = "supplier" if "sundry creditors" in ledger.group_keys else "customer" if "sundry debtors" in ledger.group_keys else None
        member_pans = {m.pan for m in members if m.pan}
        member_names = {text.normalized(m.name) for m in members}
        party, party_review = autofill_party(
            name_key=ledger.key, side=side, pan=ledger.pan, gstin=ledger.gstin, attrs=ledger.attrs,
            member_pans=member_pans, member_name_keys=member_names)
        entry.party = party.model_dump(mode="json")
        entry.needs_review = entry.needs_review or party_review

    entry.tags = bag.codes
    entry.note = "; ".join(bag.skipped) or None
    if entry.head_code is None:
        entry.needs_review = True  # nothing decided: a person must map it
    if entry.confidence < REVIEW_CONFIDENCE:
        entry.needs_review = True
    return entry


def automap(
    ledgers: list[LedgerFacts], rules: list[RuleSpec], tags: dict[str, TagSpec], members: list[MemberFacts],
    carry: dict[str, CarryRecord] | None = None,
) -> list[DraftEntry]:
    carry = carry or {}
    return [map_ledger(lg, rules, tags, members, carry.get(lg.key)) for lg in sorted(ledgers, key=lambda x: x.key)]
