"""Prior-year -> current-year ledger linking (M4 section 7.4). Pure; deterministic; never fuzzy.

Order: (1) manual links, (2) exact ``name_key`` match, (3) normalized match - only when the normalized
key is unique on BOTH sides, (4) unlinked. Fuzzy suggestions are an M13 concern (``py_ledger_link``).
"""
from __future__ import annotations

import re
from collections import Counter

from app.ingestion.normalizers import normalize_name_key

_STOP_TOKENS = {"a/c", "ac", "account", "ltd", "pvt"}
_PUNCT = re.compile(r"[^a-z0-9]")


def normalize_for_link(name_key: str) -> str:
    """name_key with ``&`` -> ``and``; the tokens a/c, ac, account, ltd, pvt, punctuation and repeated
    spaces removed (``Rent A/c`` == ``rent`` == ``Rent Account``)."""
    tokens = []
    for raw in name_key.replace("&", " and ").split():
        token = raw.strip(".,;:()")
        if token in _STOP_TOKENS:
            continue
        cleaned = _PUNCT.sub("", token)
        if cleaned:
            tokens.append(cleaned)
    return " ".join(tokens)


def link_ledgers(
    py_keys: list[str], cy_keys: list[str], manual: list[tuple[str, str]] | None = None
) -> dict[str, tuple[str | None, str]]:
    """Map each PY key -> ``(cy_key | None, method)`` with method in manual/exact/normalized/none.

    ``manual`` holds (py name, cy name) pairs as entered by the auditor; they are normalised with
    ``normalize_name_key`` here. A manual link is honoured only if both ledgers exist. Several PY
    ledgers may be manually linked to one CY ledger (a merge); automatic methods are one-to-one.
    """
    py_set, cy_set = set(py_keys), set(cy_keys)
    result: dict[str, tuple[str | None, str]] = {k: (None, "none") for k in py_keys}
    taken_cy: set[str] = set()

    for py_name, cy_name in manual or []:
        py_k, cy_k = normalize_name_key(py_name), normalize_name_key(cy_name)
        if py_k in py_set and cy_k in cy_set:
            result[py_k] = (cy_k, "manual")
            taken_cy.add(cy_k)

    for py_k in py_keys:
        if result[py_k][1] == "none" and py_k in cy_set and py_k not in taken_cy:
            result[py_k] = (py_k, "exact")
            taken_cy.add(py_k)

    rest_py = [k for k in py_keys if result[k][1] == "none"]
    rest_cy = [k for k in cy_keys if k not in taken_cy]
    py_norm = Counter(normalize_for_link(k) for k in rest_py)
    cy_norm = Counter(normalize_for_link(k) for k in rest_cy)
    cy_by_norm = {normalize_for_link(k): k for k in rest_cy}
    for py_k in rest_py:
        n = normalize_for_link(py_k)
        if n and py_norm[n] == 1 and cy_norm.get(n) == 1:
            result[py_k] = (cy_by_norm[n], "normalized")
    return result
