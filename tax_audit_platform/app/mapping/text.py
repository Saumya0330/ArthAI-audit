"""Name tokenising for the mapping rules (M5 section 5.3). Pure.

A ledger name becomes lower-case tokens: ``&`` -> ``and``, punctuation split off, and the filler words
``a/c``, ``ac``, ``account``, ``ltd``, ``pvt`` dropped (the same idea as M4's ledger linking). Rule
phrases are tokenised the same way and must appear as CONSECUTIVE whole tokens - ``rent`` never matches
``parent``, and ``bank charges`` never matches ``charges bank``.
"""
from __future__ import annotations

import re

from app.ingestion.normalizers import normalize_name_key

_FILLER = {"a/c", "ac", "account", "ltd", "pvt"}
_SPLIT = re.compile(r"[^a-z0-9]+")


def tokens(name: str) -> list[str]:
    out: list[str] = []
    for raw in normalize_name_key(name).replace("&", " and ").split():
        if raw.strip(".,;:()") in _FILLER:
            continue
        out.extend(t for t in _SPLIT.split(raw) if t)
    return out


def normalized(name: str) -> str:
    return " ".join(tokens(name))


def has_phrase(name_tokens: list[str], phrase: str) -> bool:
    want = tokens(phrase)
    n = len(want)
    if n == 0:
        return False
    return any(name_tokens[i:i + n] == want for i in range(len(name_tokens) - n + 1))


def has_any(name_tokens: list[str], phrases: list[str]) -> bool:
    return any(has_phrase(name_tokens, p) for p in phrases)
