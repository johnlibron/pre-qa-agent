import json

import pytest

from app import evals
from app.judge import OfflineJudge
from app.reports import load_samples
from app.rules import Bucket, load_rules

RULES = load_rules()


def test_every_running_llm_rule_has_a_case_that_flags_and_one_that_passes():
    cases = evals.load_cases()
    for rule in RULES:
        if rule.bucket == Bucket.LLM and not rule.disabled:
            expected = {c.expect for c in cases.get(rule.id, [])}
            assert expected == {"flagged", "passed"}, f"{rule.id} needs a flagged and a passed case"


def test_every_case_builds_a_report_the_rule_can_run_on():
    samples = load_samples()
    by_id = {r.id: r for r in RULES}
    for rule_id, cases in evals.load_cases().items():
        for case in cases:
            report = evals.build_report(case, samples)
            assert by_id[rule_id].applies(report.type, report.tags), (rule_id, case.name)
            assert set(by_id[rule_id].requires) <= report.available_inputs(), (rule_id, case.name)


def test_the_offline_stand_in_holds_its_baseline():
    scores, _ = evals.evaluate(
        RULES, evals.load_cases(), OfflineJudge(), runs=1, baseline=evals.read_baseline("offline")
    )
    assert not {s.rule_id: s.failing(offline=True) for s in scores if s.failing(offline=True)}
    assert all(s.baseline is not None for s in scores if not s.skipped), (
        "run: python -m app.evals --judge offline --update-baseline"
    )


def test_a_model_is_held_to_the_floor_and_to_its_baseline():
    low = evals.RuleScore("X-1", passes=7, total=10)
    assert low.failing(offline=False) == "under 80%" and low.failing(offline=True) == ""
    dropped = evals.RuleScore("X-1", passes=8, total=10, baseline=1.0)
    assert dropped.failing(offline=False) == "20 points under its baseline of 100%"
    held = evals.RuleScore("X-1", passes=9, total=10, baseline=1.0)
    assert held.failing(offline=False) == ""


def test_case_changes_are_applied_and_bad_paths_are_named():
    samples = load_samples()
    changes = {"fields.valuer.licence_number": None, "sections.summary": "S", "attachments.x": "X"}
    case = evals.Case(name="c", base="VAL-3002", expect="flagged", set=changes)
    report = evals.build_report(case, samples)
    assert report.fields["valuer"]["licence_number"] is None and report.sections[0].body == "S"
    assert report.attachments["x"] == "X" and samples["VAL-3002"].sections[0].body != "S"
    with pytest.raises(ValueError, match="no section"):
        evals.build_report(case.model_copy(update={"set": {"sections.nope": "x"}}), samples)


def test_the_command_exits_1_when_a_rule_fails(tmp_path, monkeypatch, capsys):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"offline": {"VAL-014": 1.0}}))
    monkeypatch.setattr(evals, "BASELINE", baseline)
    assert evals.main(["--judge", "offline", "--rules", "VAL-014", "--quiet"]) == 1
    assert "FAIL VAL-014" in capsys.readouterr().out
    assert evals.main(["--judge", "offline", "--rules", "VAL-012", "--quiet"]) == 0
