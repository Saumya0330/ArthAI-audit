"""The Form 3CD catalogue (rules/form3cd/AY2026-27.yaml) against the notified form and the CBDT e-filing schemas (V2.5, 31 March 2026) kept in tests/golden_files/form3cd."""
import json
from pathlib import Path

import pytest
import yaml

from app.m11 import catalogue
from app.m11.catalogue import CatalogueError, load_catalogue

GOLDEN = Path(__file__).resolve().parent / "golden_files" / "form3cd"
CAT = load_catalogue()


def schema(name: str) -> dict:
    return json.loads((GOLDEN / name).read_text(encoding="utf-8"))


def test_every_clause_of_the_notified_form_is_present_and_the_omitted_ones_are_not():
    clauses = {c.clause for c in CAT.clauses}
    numbers = {c.split("(")[0] for c in clauses}
    assert {str(n) for n in range(1, 28)} | {"29A", "29B", "30", "30A", "30B", "30C", "31", "32", "33", "34", "35", "36A", "36B", "37", "38", "39", "40", "41", "42", "43", "44", "8A"} <= numbers
    assert not ({"28", "29", "36"} & clauses)  # omitted by the Income-tax (Eighth Amendment) Rules, 2025 / earlier
    assert len(clauses) == len(CAT.clauses) == 83
    for sub in ("9(a)", "9(b)", "11(c)", "13(e)", "14(b)", "20(b)", "21(i)", "31(ba)", "31(bd)", "31(e)", "32(e)", "34(c)", "35(b)"):
        assert sub in clauses, sub
    assert [c.sort for c in CAT.clauses] == list(range(1, 84))
    assert CAT.form_version == "AY2026-27" and len(CAT.checksum) == 64


@pytest.mark.parametrize("name", ["schema_3CA.json", "schema_3CB.json"])
def test_every_utility_section_exists_in_the_cbdt_schema(name):
    s = schema(name)
    known = set(s["definitions"]) | set(s["properties"])
    part_a = set(s["definitions"]["PartA"]["properties"])
    for c in CAT.clauses:
        for sec in c.utility_sections:
            if sec.startswith("PartA."):
                assert sec.split(".", 1)[1] in part_a, (c.clause, sec)
            else:
                assert sec in known, (c.clause, sec)


def test_sources_defaults_and_constitution_filters():
    by = {c.clause: c for c in CAT.clauses}
    assert {c.source for c in CAT.clauses} <= set(catalogue.SOURCES)
    assert by["9(a)"].applies("partnership_firm") and by["9(a)"].applies("llp") and not by["9(a)"].applies("individual")
    assert by["32(b)"].applies("company") and not by["32(b)"].applies("partnership_firm") and by["18"].applies("individual")
    assert by["44"].source == "import" and by["44"].source_ref == "m9.clause44" and by["34(a)"].source_ref == "m10.34a" and by["40"].source_ref == "m11.ratios"
    assert by["1"].source == "identity" and by["18"].source == "computed" and by["21(d)"].source == "findings"
    # the Guidance Note allows "Nil" or "Not applicable" only where the catalogue says so: the identity and computed-by-books clauses have no default
    assert by["1"].default is None and by["18"].default is None and by["44"].default is None and by["31(a)"].default == "Nil" and by["9(a)"].default == "Not applicable"


def test_loader_refuses_a_broken_catalogue(tmp_path):
    def write(body: dict) -> Path:
        (tmp_path / "X.yaml").write_text(yaml.safe_dump(body), encoding="utf-8")
        return tmp_path

    good = {"clause": "1", "title": "t", "source": "input", "source_ref": "input", "shape": "text"}
    assert len(load_catalogue("X", write({"clauses": [good]})).clauses) == 1
    for bad, text in (({**good, "source": "magic"}, "unknown source"), ({**good, "shape": "blob"}, "unknown shape"), ({**good, "applies_to": ["pirate"]}, "unknown constitution"),
                      ({k: v for k, v in good.items() if k != "title"}, "missing 'title'")):
        with pytest.raises(CatalogueError, match=text):
            load_catalogue("X", write({"clauses": [bad]}))
    with pytest.raises(CatalogueError, match="duplicate"):
        load_catalogue("X", write({"clauses": [good, good]}))
    with pytest.raises(CatalogueError, match="no clauses"):
        load_catalogue("X", write({"clauses": []}))
