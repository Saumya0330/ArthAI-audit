"""The Form 3CD clause catalogue (M11 section 5): DATA in ``rules/form3cd/<form version>.yaml``, never in code. Clause numbers, headings, the constitutions a clause applies to,
where its value comes from, and the e-filing sections of the CBDT schema it is reported in."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_VERSION = "AY2026-27"
CATALOGUE_DIR = Path(__file__).resolve().parents[2] / "rules" / "form3cd"
SOURCES = ("identity", "computed", "import", "findings", "input", "mixed")
SHAPES = ("text", "object", "table", "yes_no")
CONSTITUTIONS = ("individual", "huf", "partnership_firm", "llp", "aop", "boi", "trust", "ajp", "local_authority", "government", "company")


class CatalogueError(Exception):
    pass


@dataclass(frozen=True)
class Clause:
    clause: str
    title: str
    applies_to: tuple[str, ...]  # empty: every constitution
    source: str
    source_ref: str
    shape: str
    default: str | None
    utility_sections: tuple[str, ...]
    sort: int

    def applies(self, constitution: str | None) -> bool:
        return not self.applies_to or constitution in self.applies_to


@dataclass(frozen=True)
class Catalogue:
    form_version: str
    clauses: tuple[Clause, ...]
    checksum: str

    def get(self, clause: str) -> Clause | None:
        return next((c for c in self.clauses if c.clause == clause), None)


def load_catalogue(version: str = DEFAULT_VERSION, directory: Path = CATALOGUE_DIR) -> Catalogue:
    path = directory / f"{version}.yaml"
    raw = path.read_bytes()
    data: dict[str, Any] = yaml.safe_load(raw) or {}
    out: list[Clause] = []
    seen: set[str] = set()
    for i, e in enumerate(data.get("clauses") or []):
        where = f"{path.name} entry {i + 1} ({e.get('clause')})"
        for req in ("clause", "title", "source", "source_ref", "shape"):
            if not e.get(req):
                raise CatalogueError(f"{where}: missing '{req}'")
        if e["clause"] in seen:
            raise CatalogueError(f"{where}: duplicate clause")
        seen.add(e["clause"])
        if e["source"] not in SOURCES:
            raise CatalogueError(f"{where}: unknown source '{e['source']}'")
        if e["shape"] not in SHAPES:
            raise CatalogueError(f"{where}: unknown shape '{e['shape']}'")
        bad = [c for c in e.get("applies_to") or [] if c not in CONSTITUTIONS]
        if bad:
            raise CatalogueError(f"{where}: unknown constitution(s) {bad}")
        out.append(Clause(e["clause"], e["title"], tuple(e.get("applies_to") or ()), e["source"], e["source_ref"], e["shape"], e.get("default"), tuple(e.get("utility_sections") or ()), i + 1))
    if not out:
        raise CatalogueError(f"{path.name}: no clauses")
    return Catalogue(data.get("form_version", version), tuple(out), hashlib.sha256(raw).hexdigest())
