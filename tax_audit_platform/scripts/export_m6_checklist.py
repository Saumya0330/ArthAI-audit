"""CA review checklist for the M6 data (plan task T1): statutory parameters, the Rule 6DD hint tags, engagement-input defaults,
keyword lists, holiday calendars and every M6 rule, with blank 'CA decision' columns.

    python scripts/export_m6_checklist.py > docs/review/m6_ca_review_checklist.csv
"""
import csv
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
RULES = ROOT / "rules"


def read(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def main() -> None:
    from app.audit import registry
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(["kind", "key", "value / description", "citations", "CA decision (ok / change / drop)", "CA comment"])
    for p in read(RULES / "packs" / "it1961" / "params" / "m6.yaml"):
        for v in p["values"]:
            w.writerow(["parameter", p["key"], f"{v['value']} from {v['effective_from']}", "; ".join(v.get("citations") or []), "", ""])
    for i in read(RULES / "packs" / "it1961" / "inputs" / "m6.yaml"):
        w.writerow(["input default", i["key"], f"{i['label']}: {i.get('default')}", "; ".join(i.get("citations") or []), "", ""])
    for key, words in read(RULES / "scrutiny" / "keywords.yaml").items():
        for word in words:
            w.writerow(["keyword", key, word, "", "", ""])
    for cal in sorted((RULES / "calendars" / "india").glob("*.yaml")):
        data = read(cal)
        for h in data["holidays"]:
            w.writerow(["holiday", str(data["year"]), f"{h['date']} {h['description']}", data.get("source", ""), "", ""])
    for r in registry.all_rules(stage="m6.scrutiny"):
        w.writerow(["rule", r.rule_id, f"{r.title}: {r.description}", "; ".join(r.citations), "", ""])


if __name__ == "__main__":
    main()
