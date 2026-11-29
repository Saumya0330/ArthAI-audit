"""M13 evaluation harness: the free evals pass on the golden sets, the metric helpers are exact, model-backed evals are refused without a budget."""
import pytest
from typer.testing import CliRunner

from app.agents import evals
from app.cli.commands import app


def test_verifier_and_plan_goldens_pass_with_a_perfect_catch_rate():
    v = evals.run("verifier", write=False)
    assert v["catch_rate"] == 1.0 and v["missed"] == [] and v["false_rejection_rate"] == 0.0 and v["falsely_rejected"] == [] and v["planted_errors"] >= 9
    p = evals.run("query_plan", write=False)
    assert p["validity_agreement"] == 1.0 and p["disagreements"] == []


def test_metrics_are_exact():
    assert evals.head_accuracy([("A", "A"), ("B", "C"), (None, "D"), ("E", "E")]) == 0.5 and evals.head_accuracy([]) == 0.0
    assert evals.tag_f1([({"a", "b"}, {"a", "c"})]) == 0.5 and evals.tag_f1([(set(), set())]) == 1.0
    assert evals.precision_recall({"x", "y"}, {"x", "z", "w"}) == (0.5, 1 / 3) and evals.precision_recall(set(), set()) == (1.0, 1.0)


def test_model_backed_evals_need_live_and_a_budget_and_say_when_there_is_no_golden_set():
    with pytest.raises(PermissionError):
        evals.run("mapping_suggest")
    with pytest.raises(FileNotFoundError):
        evals.run("mapping_suggest", live=True, budget_usd=1.0)


def test_cli_eval_command():
    r = CliRunner().invoke(app, ["eval", "verifier"])
    assert r.exit_code == 0 and "catch_rate" in r.output
    bad = CliRunner().invoke(app, ["eval", "triage"])
    assert bad.exit_code == 1 and "costs money" in bad.output
