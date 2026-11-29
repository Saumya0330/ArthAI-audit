"""Loading of the M5 reference data from ``rules/`` (M5 sections 5.1 and 5.3).

* ``rules/taxonomies/<code>/<version>/{taxonomy,heads}.yaml`` -> ``fs_taxonomy`` + ``fs_head``
* ``rules/mapping/<version>/{ruleset,rules}.yaml``            -> ``mapping_ruleset`` + ``mapping_rule``
(tags live in the rule pack, see ``app.audit.packs``).

Same discipline as M3 packs: ``parse_*`` are pure, loading is idempotent, and a version whose files
changed is REFUSED (bump the version). A ruleset is validated against the taxonomy and tag
vocabulary it names, so a typo in a head or tag code is caught at load time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.packs import LoadReport, PackLoadError, _read_yaml, directory_checksum
from app.models.audit_framework import RulePack
from app.models.mapping import (
    HEAD_NATURES, HEAD_STATEMENTS, FsHead, FsTaxonomy, MappingRule, MappingRuleset, TaxTag,
)

MATCH_KEYS = {"group_nature", "group_subtree", "name_any", "and_name_any", "not_name_any", "name_regex"}
NATURES = {"asset", "liability", "income", "expense"}


# ----------------------------------------------------------------------------------- taxonomy
@dataclass
class ParsedHead:
    code: str
    parent_code: str | None
    label: str
    statement: str
    nature: str
    mappable: bool
    sort: int
    gn_ref: str | None
    split_by: str | None
    note: str | None


@dataclass
class ParsedTaxonomy:
    code: str
    version: str
    title: str
    review_status: str
    citations: list[str]
    checksum: str
    heads: list[ParsedHead] = field(default_factory=list)


def parse_taxonomy(tax_dir: Path, known_refs: set[str]) -> ParsedTaxonomy:
    meta_path = tax_dir / "taxonomy.yaml"
    if not meta_path.exists():
        raise PackLoadError(f"{tax_dir}: taxonomy.yaml missing")
    meta = _read_yaml(meta_path) or {}
    for req in ("code", "version", "title"):
        if req not in meta:
            raise PackLoadError(f"{tax_dir.name}/taxonomy.yaml: missing '{req}'")
    cites = list(meta.get("citations") or [])
    for c in cites:
        if c not in known_refs:
            raise PackLoadError(f"taxonomy {meta['code']}: citation '{c}' is not defined in rules/law/")
    tax = ParsedTaxonomy(str(meta["code"]), str(meta["version"]), meta["title"], (meta.get("review") or {}).get("status", "draft"),
                         cites, directory_checksum(tax_dir))

    entries = (_read_yaml(tax_dir / "heads.yaml") or {}).get("heads") or []
    seen: set[str] = set()
    for i, e in enumerate(entries):
        where = f"{tax_dir.parent.name}/{tax_dir.name}/heads.yaml[{i}]"
        for req in ("code", "label", "statement", "nature"):
            if req not in e:
                raise PackLoadError(f"{where}: missing '{req}'")
        if e["code"] in seen:
            raise PackLoadError(f"{where}: duplicate head '{e['code']}'")
        seen.add(e["code"])
        if e["statement"] not in HEAD_STATEMENTS:
            raise PackLoadError(f"{where} ({e['code']}): statement must be one of {HEAD_STATEMENTS}")
        if e["nature"] not in HEAD_NATURES:
            raise PackLoadError(f"{where} ({e['code']}): nature must be one of {HEAD_NATURES}")
        tax.heads.append(ParsedHead(e["code"], e.get("parent"), e["label"], e["statement"], e["nature"], bool(e.get("mappable", True)),
                                    int(e.get("sort", 0)), e.get("gn_ref"), e.get("split_by"), e.get("note")))
    codes = {h.code for h in tax.heads}
    for h in tax.heads:
        if h.parent_code is not None:
            if h.parent_code not in codes:
                raise PackLoadError(f"head {h.code}: parent '{h.parent_code}' does not exist")
            parent = next(x for x in tax.heads if x.code == h.parent_code)
            if parent.parent_code is not None:
                raise PackLoadError(f"head {h.code}: only two levels (head, sub-head) are supported")
    return tax


# ----------------------------------------------------------------------------------- ruleset
@dataclass
class ParsedRule:
    rule_id: str
    priority: int
    match: dict[str, Any]
    set_head: str | None
    set_subhead: str | None
    add_tags: list[str]
    party_rule: bool
    unmapped: bool
    confidence: Decimal
    needs_review: bool


@dataclass
class ParsedRuleset:
    version: str
    taxonomy: tuple[str, str]
    tag_pack: tuple[str, str | None]  # (pack id, version or None = the newest loaded version)
    description: str | None
    checksum: str
    rules: list[ParsedRule] = field(default_factory=list)


def parse_ruleset_meta(rs_dir: Path) -> ParsedRuleset:
    meta_path = rs_dir / "ruleset.yaml"
    if not meta_path.exists():
        raise PackLoadError(f"{rs_dir.name}: ruleset.yaml missing")
    meta = _read_yaml(meta_path) or {}
    try:
        return ParsedRuleset(str(meta["version"]), (meta["taxonomy"]["code"], str(meta["taxonomy"]["version"])),
                             (meta["tag_pack"]["pack_id"], str(meta["tag_pack"]["version"]) if meta["tag_pack"].get("version") else None), meta.get("description"),
                             directory_checksum(rs_dir))
    except (KeyError, TypeError) as exc:
        raise PackLoadError(f"{rs_dir.name}/ruleset.yaml: needs version, taxonomy{{code,version}}, tag_pack{{pack_id,version}} ({exc})") from exc


def parse_rules(rs_dir: Path, heads: dict[str, ParsedHead | FsHead], tags: dict[str, Any]) -> list[ParsedRule]:
    """Validate ``rules.yaml`` against the head codes and tag codes it may use."""
    entries = (_read_yaml(rs_dir / "rules.yaml") or {}).get("rules") or []
    rules: list[ParsedRule] = []
    seen: set[str] = set()
    for i, e in enumerate(entries):
        where = f"mapping/{rs_dir.name}/rules.yaml[{i}] ({e.get('rule_id')})"
        for req in ("rule_id", "priority", "match", "confidence"):
            if req not in e:
                raise PackLoadError(f"{where}: missing '{req}'")
        if e["rule_id"] in seen:
            raise PackLoadError(f"{where}: duplicate rule_id")
        seen.add(e["rule_id"])
        match = e["match"] or {}
        unknown = set(match) - MATCH_KEYS
        if unknown:
            raise PackLoadError(f"{where}: unknown match keys {sorted(unknown)}")
        if not match:
            raise PackLoadError(f"{where}: an empty match would apply to every ledger")
        bad_nature = set(match.get("group_nature") or []) - NATURES
        if bad_nature:
            raise PackLoadError(f"{where}: unknown group_nature {sorted(bad_nature)}")
        try:
            confidence = Decimal(str(e["confidence"]))
        except InvalidOperation:
            raise PackLoadError(f"{where}: confidence '{e['confidence']}' is not a decimal") from None
        if not Decimal(0) <= confidence <= Decimal(1) or not isinstance(e["confidence"], str):
            raise PackLoadError(f"{where}: confidence must be a quoted decimal string between 0 and 1")
        head, sub, unmapped = e.get("set_head"), e.get("set_subhead"), bool(e.get("unmapped", False))
        if unmapped == bool(head):
            raise PackLoadError(f"{where}: exactly one of set_head or unmapped: true is required")
        if head:
            h = heads.get(head)
            if h is None or h.parent_code is not None:
                raise PackLoadError(f"{where}: set_head '{head}' is not a top-level head of the taxonomy")
            if not h.mappable:
                raise PackLoadError(f"{where}: head '{head}' is not mappable")
        if sub:
            s = heads.get(sub)
            if s is None or s.parent_code != head:
                raise PackLoadError(f"{where}: set_subhead '{sub}' is not a sub-head of '{head}'")
        groups: dict[str, str] = {}
        for tg in e.get("add_tags") or []:
            tag = tags.get(tg)
            if tag is None:
                raise PackLoadError(f"{where}: tag '{tg}' is not in the tag vocabulary")
            if tag.exclusive_group:
                if tag.exclusive_group in groups:
                    raise PackLoadError(f"{where}: tags '{groups[tag.exclusive_group]}' and '{tg}' are mutually exclusive")
                groups[tag.exclusive_group] = tg
        rules.append(ParsedRule(e["rule_id"], int(e["priority"]), match, head, sub, list(e.get("add_tags") or []),
                                bool(e.get("party_rule", False)), unmapped, confidence, bool(e.get("needs_review", False))))
    return rules


# ----------------------------------------------------------------------------------- DB loading
async def load_mapping_data(db: AsyncSession, rules_path: Path, report: LoadReport, known_refs: set[str]) -> None:
    """Idempotent; never alters a loaded taxonomy or ruleset version."""
    tax_root = rules_path / "taxonomies"
    for tax_dir in sorted(d for code in (tax_root.iterdir() if tax_root.exists() else []) if code.is_dir() for d in code.iterdir() if d.is_dir()):
        try:
            parsed = parse_taxonomy(tax_dir, known_refs)
        except PackLoadError as exc:
            report.refused.append({"item": f"taxonomy:{tax_dir.parent.name}@{tax_dir.name}", "reason": str(exc)})
            continue
        label = f"taxonomy:{parsed.code}@{parsed.version}"
        existing = (await db.execute(select(FsTaxonomy).where(FsTaxonomy.code == parsed.code, FsTaxonomy.version == parsed.version))).scalar_one_or_none()
        if existing is not None:
            if existing.checksum == parsed.checksum:
                report.unchanged.append(label)
            else:
                report.refused.append({"item": label, "reason": "files changed since this version was loaded; bump the version"})
            continue
        tax = FsTaxonomy(code=parsed.code, version=parsed.version, title=parsed.title, checksum=parsed.checksum,
                         review_status=parsed.review_status, citations=parsed.citations)
        db.add(tax)
        await db.flush()
        for h in parsed.heads:
            db.add(FsHead(taxonomy_id=tax.id, code=h.code, parent_code=h.parent_code, label=h.label, statement=h.statement,
                          nature=h.nature, mappable=h.mappable, sort=h.sort, gn_ref=h.gn_ref, split_by=h.split_by, note=h.note))
        await db.flush()
        report.loaded.append(label)

    rs_root = rules_path / "mapping"
    for rs_dir in sorted(d for d in (rs_root.iterdir() if rs_root.exists() else []) if d.is_dir()):
        label = f"mapping-ruleset:{rs_dir.name}"
        try:
            meta = parse_ruleset_meta(rs_dir)
            tax = (await db.execute(select(FsTaxonomy).where(FsTaxonomy.code == meta.taxonomy[0], FsTaxonomy.version == meta.taxonomy[1]))).scalar_one_or_none()
            pack_q = select(RulePack).where(RulePack.pack_id == meta.tag_pack[0])
            if meta.tag_pack[1]:
                pack_q = pack_q.where(RulePack.version == meta.tag_pack[1])
            pack = (await db.execute(pack_q.order_by(RulePack.loaded_at.desc(), RulePack.version.desc()).limit(1))).scalar_one_or_none()
            if tax is None:
                raise PackLoadError(f"taxonomy {meta.taxonomy[0]}@{meta.taxonomy[1]} is not loaded")
            if pack is None:
                raise PackLoadError(f"rule pack {meta.tag_pack[0]}{'@' + meta.tag_pack[1] if meta.tag_pack[1] else ''} is not loaded")
            existing = (await db.execute(select(MappingRuleset).where(MappingRuleset.version == meta.version))).scalar_one_or_none()
            if existing is not None:
                if existing.checksum == meta.checksum:
                    report.unchanged.append(label)
                else:
                    report.refused.append({"item": label, "reason": "files changed since this version was loaded; bump the version"})
                continue
            heads = {h.code: h for h in (await db.execute(select(FsHead).where(FsHead.taxonomy_id == tax.id))).scalars()}
            tags = {t.code: t for t in (await db.execute(select(TaxTag).where(TaxTag.rule_pack_id == pack.id))).scalars()}
            rules = parse_rules(rs_dir, heads, tags)
        except PackLoadError as exc:
            report.refused.append({"item": label, "reason": str(exc)})
            continue
        rs = MappingRuleset(version=meta.version, checksum=meta.checksum, taxonomy_id=tax.id, rule_pack_id=pack.id, description=meta.description)
        db.add(rs)
        await db.flush()
        for r in rules:
            db.add(MappingRule(ruleset_id=rs.id, rule_id=r.rule_id, priority=r.priority, match=r.match, set_head=r.set_head,
                               set_subhead=r.set_subhead, add_tags=r.add_tags, party_rule=r.party_rule, unmapped=r.unmapped,
                               confidence=r.confidence, needs_review=r.needs_review))
        await db.flush()
        report.loaded.append(label)
