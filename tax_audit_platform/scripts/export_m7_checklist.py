"""CA review checklist for the M7 data (plan task T1): engagement-input defaults, the unusual-combination catalogue, the code constants
and every M7 rule, with blank 'CA decision' columns.

    python scripts/export_m7_checklist.py > docs/review/m7_ca_review_checklist.csv
"""
import csv
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    from app.audit import registry
    from app.audit.registry_loader import ensure_loaded
    from app.m7 import engine

    ensure_loaded()
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["kind", "key", "value / description", "citations", "CA decision (ok / change / drop)", "CA comment"])
    for i in yaml.safe_load((ROOT / "rules/packs/it1961/inputs/m7.yaml").read_text(encoding="utf-8")):
        w.writerow(["input default", i["key"], f"{i['label']}: {i.get('default')}", "; ".join(i.get("citations") or []), "", ""])
    for c in yaml.safe_load((ROOT / "rules/jet/combinations.yaml").read_text(encoding="utf-8"))["combinations"]:
        w.writerow(["combination", c["code"], f"{c['description']}  Dr {c['debit']}  Cr {c['credit']}", "SA240", "", ""])
    for name in ("RARE_PAIR_MAX", "BENFORD_MAD_LIMIT", "EXPECTED_SHARE", "ENDING_MIN_GROUP"):
        w.writerow(["constant", name, str(getattr(engine, name)), "framework / literature constant", "", ""])
    w.writerow(["constant", "ending-digit patterns", "whole rupees, 4+ digits, ends in 999 or one repeated digit", "SA240", "", ""])
    w.writerow(["constant", "timestamp field names", f"{engine.CREATED_KEYS} {engine.ALTERED_KEYS} [VERIFY against a real export]", "", "", ""])
    for r in registry.all_rules(stage="m7.jet"):
        w.writerow(["rule", r.rule_id, f"{r.title}: {r.description}", "; ".join(r.citations), "", ""])


if __name__ == "__main__":
    main()
