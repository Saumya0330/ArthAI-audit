"""CA review checklist for the M5 reference data (plan task T1): one CSV with every head, tag and mapping rule
and a blank 'CA decision' column, so a reviewer can sign off (or change) each line before the data is marked reviewed.

    python scripts/export_mapping_checklist.py > docs/review/m5_ca_review_checklist.csv
"""
import csv
import sys
from pathlib import Path

import yaml

RULES = Path(__file__).resolve().parent.parent / "rules"


def read(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def main() -> None:
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["kind", "code / rule id", "label / description", "details", "citations", "CA decision (ok / change / drop)", "CA comment"])
    for tax in sorted((RULES / "taxonomies").glob("*/*")):
        for h in read(tax / "heads.yaml")["heads"]:
            w.writerow(["head", h["code"], h["label"], f"{h['statement']} / {h['nature']}" + (f" / sub-head of {h['parent']}" if h.get("parent") else ""),
                        h.get("gn_ref") or "ICAI GN on non-corporate financial statements [VERIFY]", "", ""])
    for tags in sorted((RULES / "packs").glob("*/tags.yaml")):
        for t in read(tags):
            w.writerow(["tag", t["code"], t["label"], f"{t['category']} / applies to {t['applies_to']}" + (f" / exclusive: {t['exclusive_group']}" if t.get("exclusive_group") else ""),
                        "; ".join(t.get("citations") or []), "", ""])
    for rs in sorted((RULES / "mapping").glob("*")):
        for r in read(rs / "rules.yaml")["rules"]:
            outcome = "UNMAPPED (manual)" if r.get("unmapped") else f"{r['set_head']}" + (f" > {r['set_subhead']}" if r.get("set_subhead") else "")
            match = "; ".join(f"{k}={v}" for k, v in r["match"].items())
            w.writerow(["rule", r["rule_id"], f"{match}", f"{outcome}; tags {r.get('add_tags') or []}; confidence {r['confidence']}"
                        + ("; needs review" if r.get("needs_review") else ""), "", "", ""])


if __name__ == "__main__":
    main()
