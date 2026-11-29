"""Prompt files (M13 section 3.2): ``app/llm/prompts/<alias>/<version>.md`` with a header between ``---`` lines (alias, version, schema, changelog). A change is a NEW version file, and the version is stored on every
suggestion and ``llm_call``. Prompts are instructions and an output contract, never examples with real client data."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HEADER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.S)


@dataclass(frozen=True)
class Prompt:
    alias: str
    version: str
    schema: str
    changelog: str
    text: str


def _num(v: str) -> int:
    m = re.match(r"v(\d+)$", v)
    return int(m.group(1)) if m else -1


def versions(alias: str) -> list[str]:
    return sorted((p.stem for p in (ROOT / alias).glob("*.md")), key=_num)


@lru_cache(maxsize=64)
def load(alias: str, version: str | None = None) -> Prompt:
    """The prompt of an alias (the latest version unless one is named)."""
    found = versions(alias)
    if not found:
        raise FileNotFoundError(f"no prompt for {alias}")
    v = version or found[-1]
    raw = (ROOT / alias / f"{v}.md").read_text(encoding="utf-8")
    m = HEADER.match(raw)
    if not m:
        raise ValueError(f"{alias}/{v}.md has no header")
    head = dict(line.split(":", 1) for line in m[1].splitlines() if ":" in line)
    head = {k.strip(): val.strip() for k, val in head.items()}
    for key in ("alias", "version", "schema", "changelog"):
        if not head.get(key):
            raise ValueError(f"{alias}/{v}.md header misses {key}")
    if head["alias"] != alias or head["version"] != v:
        raise ValueError(f"{alias}/{v}.md header does not match its path")
    return Prompt(alias, v, head["schema"], head["changelog"], m[2].strip())
