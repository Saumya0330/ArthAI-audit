"""Rule-pack and law-reference loading (M3 §5, §9.1).

``parse_*`` functions are PURE (files in, validated structures out, no DB) so they are easy to test.
``load_rules`` writes to the DB, idempotently, refusing to alter an already-loaded pack version.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums
from app.audit.values import ValueInvalid, canonical
from app.models.audit_framework import InputDefinition, LawReference, RulePack, RuleParam

log = logging.getLogger(__name__)


class PackLoadError(Exception):
    """A pack/law file violates the loader rules (§5.3). The message names file and key."""


# ----------------------------------------------------------------------------------- parsed types
@dataclass
class ParsedParam:
    key: str
    type: str
    scope: str
    description: str | None
    verify_status: str
    windows: list[dict[str, Any]]  # value (canonical), effective_from, effective_to, citations, note


@dataclass
class ParsedInput:
    key: str
    label: str
    type: str
    options: list | None
    table_columns: list | None
    default: Any
    applies_to_constitutions: list[str] | None
    required_for_stages: list[str]
    help: str | None
    citations: list[str]


@dataclass
class ParsedTag:
    code: str
    label: str
    category: str
    applies_to: str
    exclusive_group: str | None
    used_by: list[str]
    citations: list[str]
    description: str | None


@dataclass
class ParsedPack:
    pack_id: str
    version: str
    title: str
    act: str | None
    supported_from: date
    supported_to: date
    release_notes: list[str]
    review_status: str
    checksum: str
    params: list[ParsedParam] = field(default_factory=list)
    inputs: list[ParsedInput] = field(default_factory=list)
    tags: list[ParsedTag] = field(default_factory=list)


# ----------------------------------------------------------------------------------- helpers
def _as_date(value: Any, where: str) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise PackLoadError(f"{where}: '{value}' is not a YYYY-MM-DD date")


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f" (line {mark.line + 1})" if mark else ""
        raise PackLoadError(f"{path.name}: invalid YAML{line}: {exc}") from exc


def directory_checksum(directory: Path) -> str:
    """sha256 over (relative path, content) of every file; line endings normalised so a Windows
    checkout and a Linux checkout agree."""
    digest = hashlib.sha256()
    for file in sorted(p for p in directory.rglob("*") if p.is_file()):
        digest.update(file.relative_to(directory).as_posix().encode())
        digest.update(b"\0")
        digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


# ----------------------------------------------------------------------------------- law references
def parse_law_directory(law_dir: Path) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for file in sorted(law_dir.glob("*.yaml")):
        entries = _read_yaml(file) or []
        if not isinstance(entries, list):
            raise PackLoadError(f"{file.name}: expected a list of law references")
        for i, e in enumerate(entries):
            where = f"{file.name}[{i}]"
            for req in ("ref_id", "source_type", "authority_level", "title", "citation_text"):
                if req not in e:
                    raise PackLoadError(f"{where}: missing '{req}'")
            if e["source_type"] not in enums.LAW_SOURCE_TYPES:
                raise PackLoadError(f"{where}: unknown source_type '{e['source_type']}'")
            if e["authority_level"] not in (1, 2, 3, 4):
                raise PackLoadError(f"{where}: authority_level must be 1-4")
            version = str(e.get("version", "1"))
            if (e["ref_id"], version) in seen:
                raise PackLoadError(f"{where}: duplicate ref_id '{e['ref_id']}' version {version}")
            seen.add((e["ref_id"], version))
            refs.append({
                "ref_id": e["ref_id"], "source_type": e["source_type"], "authority_level": e["authority_level"],
                "title": e["title"], "citation_text": e["citation_text"], "summary": e.get("summary"),
                "url": e.get("url"),
                "effective_from": _as_date(e["effective_from"], where) if e.get("effective_from") else None,
                "effective_to": _as_date(e["effective_to"], where) if e.get("effective_to") else None,
                "version": version,
            })
    return refs


# ----------------------------------------------------------------------------------- packs
def parse_pack(pack_dir: Path, known_refs: set[str]) -> ParsedPack:
    """Validate a pack directory against the §5.3 hard rules and return it parsed."""
    meta_path = pack_dir / "pack.yaml"
    if not meta_path.exists():
        raise PackLoadError(f"{pack_dir.name}: pack.yaml missing")
    meta = _read_yaml(meta_path) or {}
    for req in ("pack_id", "version", "title", "supported_fy"):
        if req not in meta:
            raise PackLoadError(f"{pack_dir.name}/pack.yaml: missing '{req}'")
    fy = meta["supported_fy"]
    supported_from = _as_date(fy.get("from"), "pack.yaml supported_fy.from")
    supported_to = _as_date(fy.get("to"), "pack.yaml supported_fy.to")
    if supported_to < supported_from:
        raise PackLoadError("pack.yaml: supported_fy.to is before supported_fy.from")
    review = (meta.get("review") or {}).get("status", "draft")
    if review not in enums.REVIEW_STATUSES:
        raise PackLoadError(f"pack.yaml: review.status '{review}' invalid")

    pack = ParsedPack(
        pack_id=str(meta["pack_id"]), version=str(meta["version"]), title=meta["title"], act=meta.get("act"),
        supported_from=supported_from, supported_to=supported_to,
        release_notes=list(meta.get("release_notes") or []), review_status=review,
        checksum=directory_checksum(pack_dir),
    )

    keys: set[str] = set()
    for file in sorted((pack_dir / "params").glob("*.yaml")) if (pack_dir / "params").exists() else []:
        for i, entry in enumerate(_read_yaml(file) or []):
            where = f"{pack.pack_id}/params/{file.name}[{i}]"
            param = _parse_param(entry, where, known_refs, supported_from, supported_to)
            if param.key in keys:
                raise PackLoadError(f"{where}: duplicate key '{param.key}'")
            keys.add(param.key)
            pack.params.append(param)

    in_keys: set[str] = set()
    for file in sorted((pack_dir / "inputs").glob("*.yaml")) if (pack_dir / "inputs").exists() else []:
        for i, entry in enumerate(_read_yaml(file) or []):
            where = f"{pack.pack_id}/inputs/{file.name}[{i}]"
            inp = _parse_input(entry, where, known_refs)
            if inp.key in in_keys:
                raise PackLoadError(f"{where}: duplicate input key '{inp.key}'")
            in_keys.add(inp.key)
            pack.inputs.append(inp)

    tags_file = pack_dir / "tags.yaml"
    if tags_file.exists():
        tag_codes: set[str] = set()
        for i, entry in enumerate(_read_yaml(tags_file) or []):
            where = f"{pack.pack_id}/tags.yaml[{i}]"
            tag = _parse_tag(entry, where, known_refs)
            if tag.code in tag_codes:
                raise PackLoadError(f"{where}: duplicate tag '{tag.code}'")
            tag_codes.add(tag.code)
            pack.tags.append(tag)
    return pack


def _parse_tag(entry: dict, where: str, known_refs: set[str]) -> ParsedTag:
    from app.models.mapping import TAG_APPLIES_TO, TAG_CATEGORIES

    for req in ("code", "label", "category", "applies_to"):
        if req not in entry:
            raise PackLoadError(f"{where}: missing '{req}'")
    where = f"{where} ({entry['code']})"
    if entry["category"] not in TAG_CATEGORIES:
        raise PackLoadError(f"{where}: unknown category '{entry['category']}'")
    if entry["applies_to"] not in TAG_APPLIES_TO:
        raise PackLoadError(f"{where}: unknown applies_to '{entry['applies_to']}'")
    cites = list(entry.get("citations") or [])
    if not cites:
        raise PackLoadError(f"{where}: every tag needs at least one citation")
    for c in cites:
        if c not in known_refs:
            raise PackLoadError(f"{where}: citation '{c}' is not defined in rules/law/")
    return ParsedTag(entry["code"], entry["label"], entry["category"], entry["applies_to"], entry.get("exclusive_group"),
                     list(entry.get("used_by") or []), cites, entry.get("description"))


def _parse_param(entry: dict, where: str, known_refs: set[str], sup_from: date, sup_to: date) -> ParsedParam:
    for req in ("key", "type", "scope", "values"):
        if req not in entry:
            raise PackLoadError(f"{where}: missing '{req}'")
    key = entry["key"]
    where = f"{where} ({key})"
    if entry["type"] not in enums.PARAM_TYPES:
        raise PackLoadError(f"{where}: unknown type '{entry['type']}'")
    if entry["scope"] not in enums.PARAM_SCOPES:
        raise PackLoadError(f"{where}: unknown scope '{entry['scope']}'")
    verify = entry.get("verify_status", "unverified")
    if verify not in enums.VERIFY_STATUSES:
        raise PackLoadError(f"{where}: verify_status '{verify}' invalid")
    columns = entry.get("table_columns")
    options = entry.get("options")

    windows: list[dict[str, Any]] = []
    for j, v in enumerate(entry["values"] or []):
        vwhere = f"{where} values[{j}]"
        if "value" not in v or "effective_from" not in v:
            raise PackLoadError(f"{vwhere}: needs 'value' and 'effective_from'")
        try:
            value = canonical(entry["type"], v["value"], options=options, columns=columns)
        except ValueInvalid as exc:
            raise PackLoadError(f"{vwhere}: {exc}") from exc
        cites = list(v.get("citations") or [])
        if not cites:
            raise PackLoadError(f"{vwhere}: every value needs at least one citation")
        for c in cites:
            if c not in known_refs:
                raise PackLoadError(f"{vwhere}: citation '{c}' is not defined in rules/law/")
        frm = _as_date(v["effective_from"], vwhere)
        to = _as_date(v["effective_to"], vwhere) if v.get("effective_to") else None
        if to is not None and to < frm:
            raise PackLoadError(f"{vwhere}: effective_to is before effective_from")
        windows.append({"value": value, "effective_from": frm, "effective_to": to, "citations": cites,
                        "note": v.get("note")})
    if not windows:
        raise PackLoadError(f"{where}: no values")

    windows.sort(key=lambda w: w["effective_from"])
    for a, b in zip(windows, windows[1:]):
        if a["effective_to"] is None or a["effective_to"] >= b["effective_from"]:
            raise PackLoadError(f"{where}: effective windows overlap ({a['effective_from']} .. {a['effective_to']} vs {b['effective_from']})")
    # Rule 4: the whole supported FY range must be covered, no gap
    cursor = sup_from
    for w in windows:
        if w["effective_from"] > cursor:
            break
        end = w["effective_to"]
        if end is None:
            cursor = sup_to + timedelta(days=1)
            break
        cursor = max(cursor, end + timedelta(days=1))
    if cursor <= sup_to:
        raise PackLoadError(f"{where}: values do not cover the supported range {sup_from}..{sup_to} (gap from {cursor})")
    return ParsedParam(key, entry["type"], entry["scope"], entry.get("description"), verify, windows)


def _parse_input(entry: dict, where: str, known_refs: set[str]) -> ParsedInput:
    for req in ("key", "label", "type"):
        if req not in entry:
            raise PackLoadError(f"{where}: missing '{req}'")
    if entry["type"] not in enums.INPUT_TYPES:
        raise PackLoadError(f"{where}: unknown input type '{entry['type']}'")
    for c in entry.get("citations") or []:
        if c not in known_refs:
            raise PackLoadError(f"{where}: citation '{c}' is not defined in rules/law/")
    if entry["type"] == "table" and not entry.get("table_columns"):
        raise PackLoadError(f"{where}: table input needs table_columns")
    default = entry.get("default")
    if default is not None and default != "$derived":
        try:
            default = canonical(entry["type"], default, options=entry.get("options"), columns=entry.get("table_columns"))
        except ValueInvalid as exc:
            raise PackLoadError(f"{where}: default: {exc}") from exc
    return ParsedInput(
        key=entry["key"], label=entry["label"], type=entry["type"], options=entry.get("options"),
        table_columns=entry.get("table_columns"), default=default,
        applies_to_constitutions=entry.get("applies_to_constitutions"),
        required_for_stages=list(entry.get("required_for_stages") or []),
        help=entry.get("help"), citations=list(entry.get("citations") or []),
    )


# ----------------------------------------------------------------------------------- DB loading
@dataclass
class LoadReport:
    loaded: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    refused: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"loaded": self.loaded, "unchanged": self.unchanged, "refused": self.refused}


_LAW_FIELDS = ("source_type", "authority_level", "title", "citation_text", "summary", "url",
               "effective_from", "effective_to")


async def load_rules(db: AsyncSession, rules_path: Path, *, enable_selftest: bool = False) -> LoadReport:
    """Load law references, then packs. Idempotent; never modifies a loaded pack version."""
    report = LoadReport()
    law_dir = rules_path / "law"
    refs = parse_law_directory(law_dir) if law_dir.exists() else []

    for ref in refs:
        label = f"law:{ref['ref_id']}@{ref['version']}"
        existing = (
            await db.execute(select(LawReference).where(
                LawReference.ref_id == ref["ref_id"], LawReference.version == ref["version"]))
        ).scalar_one_or_none()
        if existing is None:
            db.add(LawReference(
                **ref,
                search_tsv=func.to_tsvector(
                    cast("english", REGCONFIG),
                    " ".join([ref["ref_id"], ref["title"], ref["citation_text"], ref["summary"] or ""]),
                ),
            ))
            report.loaded.append(label)
        elif all(getattr(existing, f) == ref[f] for f in _LAW_FIELDS):
            report.unchanged.append(label)
        else:
            report.refused.append({"item": label, "reason": "content differs from the loaded version; bump the version"})
    await db.flush()

    known = {
        r for (r,) in (await db.execute(select(LawReference.ref_id).distinct())).all()
    }

    packs_dir = rules_path / "packs"
    for pack_dir in sorted(p for p in packs_dir.iterdir() if p.is_dir()) if packs_dir.exists() else []:
        if pack_dir.name == "selftest" and not enable_selftest:
            continue
        try:
            parsed = parse_pack(pack_dir, known)
        except PackLoadError as exc:
            report.refused.append({"item": f"pack:{pack_dir.name}", "reason": str(exc)})
            continue
        label = f"pack:{parsed.pack_id}@{parsed.version}"
        existing = (
            await db.execute(select(RulePack).where(RulePack.pack_id == parsed.pack_id, RulePack.version == parsed.version))
        ).scalar_one_or_none()
        if existing is not None:
            if existing.checksum == parsed.checksum:
                report.unchanged.append(label)
            else:
                report.refused.append({"item": label, "reason": "files changed since this version was loaded; bump pack.yaml version"})
            continue
        await _insert_pack(db, parsed)
        report.loaded.append(label)

    from app.mapping.loader import load_mapping_data  # taxonomies and rulesets depend on the packs just loaded

    await load_mapping_data(db, rules_path, report, known)
    await db.commit()
    return report


async def _insert_pack(db: AsyncSession, parsed: ParsedPack) -> None:
    pack = RulePack(
        pack_id=parsed.pack_id, version=parsed.version, title=parsed.title,
        supported_fy_from=parsed.supported_from, supported_fy_to=parsed.supported_to,
        checksum=parsed.checksum, review_status=parsed.review_status, release_notes=parsed.release_notes,
    )
    db.add(pack)
    await db.flush()
    for p in parsed.params:
        for w in p.windows:
            db.add(RuleParam(
                rule_pack_id=pack.id, key=p.key, type=p.type, scope=p.scope, value=w["value"],
                effective_from=w["effective_from"], effective_to=w["effective_to"],
                citations=w["citations"], verify_status=p.verify_status, description=p.description,
            ))
    for i in parsed.inputs:
        db.add(InputDefinition(
            rule_pack_id=pack.id, key=i.key, label=i.label, type=i.type, options=i.options,
            table_columns=i.table_columns, default=i.default,
            applies_to_constitutions=i.applies_to_constitutions, required_for_stages=i.required_for_stages,
            help=i.help, citations=i.citations,
        ))
    from app.models.mapping import TaxTag

    for tg in parsed.tags:
        db.add(TaxTag(
            rule_pack_id=pack.id, code=tg.code, label=tg.label, category=tg.category, applies_to=tg.applies_to,
            exclusive_group=tg.exclusive_group, used_by=tg.used_by, citations=tg.citations, description=tg.description,
        ))
    await db.flush()
