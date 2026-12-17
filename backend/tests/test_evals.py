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
    scores, _, _ = evals.evaluate(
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
    baseline.write_text(json.dumps({"offline": {"VAL-014": 1.0, "VAL-012": 1.0}}))
    monkeypatch.setattr(evals, "BASELINE", baseline)
    assert evals.main(["--judge", "offline", "--rules", "VAL-014", "--quiet"]) == 1
    assert "FAIL VAL-014" in capsys.readouterr().out
    assert evals.main(["--judge", "offline", "--rules", "VAL-012", "--quiet"]) == 0


def test_updating_some_rules_keeps_the_other_rules_baselines(tmp_path, monkeypatch, capsys):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"offline": {"VAL-014": 0.333, "VAL-012": 0.5}, "gemini:x": {"VAL-012": 1.0}}))
    monkeypatch.setattr(evals, "BASELINE", baseline)
    assert evals.main(["--judge", "offline", "--rules", "VAL-012", "--update-baseline", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["rule_id"] == "VAL-012"  # stdout stays JSON
    assert json.loads(baseline.read_text()) == {
        "offline": {"VAL-014": 0.333, "VAL-012": 1.0},
        "gemini:x": {"VAL-012": 1.0},
    }


def test_a_judge_that_becomes_unavailable_stops_the_run_but_keeps_the_scores_so_far():
    from app.judge import JudgeUnavailable, OfflineJudge

    class RunsOut(OfflineJudge):
        def __init__(self):
            super().__init__()
            self.left = 3

        def judge(self, report, rules):
            self.left -= 1
            if self.left < 0:
                raise JudgeUnavailable("Gemini's free daily quota is used up.")
            return super().judge(report, rules)

    rules = [r for r in RULES if r.id in {"EXP-011", "EXP-012", "VAL-012"}]
    scores, _, stopped = evals.evaluate(rules, evals.load_cases(), RunsOut(), runs=1, baseline={})
    assert "daily quota" in stopped
    assert [s.rule_id for s in scores][:1] == ["EXP-011"] and scores[0].total == 2 and not scores[0].partial
    cut = scores[1]
    assert cut.rule_id == "EXP-012" and cut.total == 1 and cut.partial
    assert cut.failing(offline=False) == ""  # a part-scored rule gets no verdict


def test_a_retry_the_judge_cannot_answer_stops_the_run_too():
    from app.judge import JudgeResult, JudgeUnavailable

    class SilentThenGone:
        name = "x"
        calls = 0

        def judge(self, report, rules):
            self.calls += 1
            if self.calls > 1:
                raise JudgeUnavailable("Gemini's free daily quota is used up.")
            return JudgeResult(judgements=[], usage=evals.Usage(), model="x")

    rules = [r for r in RULES if r.id == "EXP-011"]
    scores, _, stopped = evals.evaluate(rules, evals.load_cases(), SilentThenGone(), runs=1, baseline={})
    assert "daily quota" in stopped and scores == []


def test_a_drop_of_exactly_ten_points_passes_despite_the_rounded_baseline():
    assert evals.RuleScore("X-1", passes=26, total=30, baseline=round(29 / 30, 3)).failing(offline=False) == ""
    assert evals.RuleScore("X-1", passes=18, total=25, baseline=round(23 / 28, 3)).failing(offline=False)


def test_pace_spaces_the_model_calls_for_rate_limited_free_tiers():
    from app.judge import OfflineJudge as Model

    class Counted(Model):
        name = "gemini:paced"  # not "offline", so every run of every case is asked

        def __init__(self):
            super().__init__()
            self.calls = 0

        def judge(self, report, rules):
            self.calls += 1
            return super().judge(report, rules)

    judge, waits = Counted(), []
    rules = [r for r in RULES if r.id in {"EXP-011", "EXP-012"}]
    evals.evaluate(rules, evals.load_cases(), judge, runs=1, baseline={}, pace=4.0, sleep=waits.append)
    assert judge.calls >= 4 and waits == [4.0] * (judge.calls - 1)  # none before the first call


def test_the_pace_option_reaches_the_model_calls(monkeypatch):
    waits = []
    monkeypatch.setattr(evals.time, "sleep", waits.append)
    monkeypatch.setattr(
        "app.service.make_judge", lambda settings: type("Paced", (OfflineJudge,), {"name": "gemini:x"})()
    )
    evals.main(["--rules", "EXP-011", "--runs", "1", "--pace", "0.5", "--quiet"])
    assert waits and set(waits) == {0.5}
