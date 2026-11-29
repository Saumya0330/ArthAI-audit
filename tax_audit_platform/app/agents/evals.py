"""Evaluation harness (M13 section 9). Golden sets live in ``tests/evals/golden/<alias>.json`` (synthetic data only, never a client's); results are written to ``tests/evals/results/<alias>/<date>.json``.

Two sets need no model and cost nothing: ``verifier`` (planted errors must all be caught by the deterministic layer) and ``query_plan`` (the validator accepts exactly the valid plans). The other aliases need
CA-reviewed golden sets (mapping, narration leads, drafting, triage) and a live provider; they are NOT built yet and ``run`` says so instead of pretending. Running a live eval spends money, so it is only done
with ``live=True`` AND a budget (see the CLI ``audit eval``). The metric helpers are exact and tested."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from app.agents import planner, verifier

ROOT = Path(__file__).resolve().parents[2] / "tests" / "evals"
FREE = ("verifier", "query_plan")


def load_golden(alias: str) -> dict[str, Any]:
    path = ROOT / "golden" / f"{alias}.json"
    if not path.exists():
        raise FileNotFoundError(f"no golden set for {alias} yet (needs CA-reviewed synthetic examples)")
    return json.loads(path.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------------------------- metrics
def head_accuracy(pairs: list[tuple[str | None, str | None]]) -> float:
    """Share of ledgers whose suggested head equals the expected head; ``pairs`` = [(suggested, expected)]."""
    return sum(1 for s, e in pairs if s == e) / len(pairs) if pairs else 0.0


def tag_f1(pairs: list[tuple[set[str], set[str]]]) -> float:
    """Micro-averaged F1 of the suggested tags against the expected tags."""
    tp = sum(len(s & e) for s, e in pairs)
    fp = sum(len(s - e) for s, e in pairs)
    fn = sum(len(e - s) for s, e in pairs)
    return 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 1.0


def precision_recall(predicted: set[str], expected: set[str]) -> tuple[float, float]:
    tp = len(predicted & expected)
    return (tp / len(predicted) if predicted else 1.0, tp / len(expected) if expected else 1.0)


# ----------------------------------------------------------------------------------------------- free evals
def verifier_eval(golden: dict[str, Any]) -> dict[str, Any]:
    sources = [verifier.Source(s["id"], s["text"], s.get("kind", "data"), s.get("parties", [])) for s in golden["sources"]]
    planted = [c for c in golden["cases"] if not c["expect_pass"]]
    good = [c for c in golden["cases"] if c["expect_pass"]]
    missed = [c["name"] for c in planted if verifier.deterministic_check(c["text"], sources)["passed"]]
    rejected = [c["name"] for c in good if not verifier.deterministic_check(c["text"], sources)["passed"]]
    return {"cases": len(golden["cases"]), "planted_errors": len(planted), "catch_rate": 1 - len(missed) / len(planted) if planted else 1.0, "missed": missed,
            "false_rejection_rate": len(rejected) / len(good) if good else 0.0, "falsely_rejected": rejected}


def plan_eval(golden: dict[str, Any]) -> dict[str, Any]:
    wrong = [c["name"] for c in golden["cases"] if planner.validate(c["plan"])["valid"] != c["expect_valid"]]
    return {"cases": len(golden["cases"]), "validity_agreement": 1 - len(wrong) / len(golden["cases"]), "disagreements": wrong}


def run(alias: str, *, live: bool = False, budget_usd: float | None = None, write: bool = True) -> dict[str, Any]:
    """Runs the eval of one alias. Model-backed evals are refused unless ``live`` and a budget are given (they spend money) and, for now, have no golden set at all."""
    if alias in FREE:
        golden = load_golden(alias)
        result = verifier_eval(golden) if alias == "verifier" else plan_eval(golden)
        result["cost_usd"] = 0
    else:
        if not live or not budget_usd:
            raise PermissionError(f"the {alias} eval calls the model and costs money: pass --live and --budget-usd")
        load_golden(alias)  # raises when there is no golden set yet
        raise NotImplementedError(f"the live eval runner for {alias} is not built yet")
    result.update(alias=alias, date=date.today().isoformat())
    if write:
        out = ROOT / "results" / alias
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{result['date']}.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    return result
