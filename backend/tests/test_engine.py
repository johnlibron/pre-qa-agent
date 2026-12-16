from app import engine
from app.judge import Judgement, JudgeResult, RecordedValue, Usage
from app.rules import load_rules

RULES = load_rules()


def by_id(findings):
    return {f.rule_id: f for f in findings}


def test_quick_checks_decide_code_and_text_rules(samples):
    report = samples["EXP-1002"]
    runnable, _ = engine.select(RULES, report)
    findings = by_id(engine.quick_checks(report, runnable))
    assert findings["EXP-001"].status == "flagged"
    assert findings["EXP-001"].decided_by == "code"
    assert findings["EXP-007"].status == "flagged"
    assert findings["EXP-007"].decided_by == "classifier"
    assert findings["EXP-007"].classifier[-1].matched == ["wine"]
    assert "EXP-009" not in findings  # LLM rules wait for the model


def test_missing_attachment_means_could_not_run(samples):
    report = samples["INC-2002"]
    runnable, not_run = engine.select(RULES, report)
    assert [f.rule_id for f in not_run] == ["INC-010"]
    assert "witness_statements" in not_run[0].reason
    assert "INC-010" not in {r.id for r in runnable}


def test_disabled_rules_never_run(samples):
    runnable, not_run = engine.select(RULES, samples["INC-2001"])
    assert "INC-012" not in {r.id for r in runnable} | {f.rule_id for f in not_run}


def test_batches_respect_the_rule_limit():
    llm_rules = [r for r in RULES if r.bucket == "llm" and r.applies("expense_claim", [])]
    batches = engine.plan_batches(llm_rules, max_rules=3, max_chars=24_000)
    assert [len(b) for b in batches] == [3, 1]
    assert engine.plan_batches(llm_rules, max_rules=30, max_chars=500) != [[r.id for r in llm_rules]]


class ScriptedJudge:
    """Returns prepared judgements, so engine behaviour can be tested without a model."""

    name = "scripted"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def judge(self, report, rules):
        self.calls.append([r.id for r in rules])
        return self.responses.pop(0)


def test_a_skipped_rule_is_asked_again_on_its_own(samples):
    report = samples["EXP-1001"]
    rules = [r for r in RULES if r.id in {"EXP-009", "EXP-010"}]
    judge = ScriptedJudge(
        JudgeResult([Judgement(rule_id="EXP-009", reason="fine", flagged=False)], Usage(10, 5)),
        JudgeResult([Judgement(rule_id="EXP-010", reason="hmm", flagged=True)], Usage(3, 2)),
    )
    findings, usage, _ = engine.judge_batch(report, rules, judge)
    assert judge.calls == [["EXP-009", "EXP-010"], ["EXP-010"]]
    assert by_id(findings)["EXP-010"].status == "flagged"
    assert (usage.input_tokens, usage.output_tokens) == (13, 7)


def test_still_missing_after_retry_is_not_assessed(samples):
    rules = [r for r in RULES if r.id == "EXP-009"]
    judge = ScriptedJudge(JudgeResult([], Usage()), JudgeResult([], Usage()))
    findings, _, _ = engine.judge_batch(samples["EXP-1001"], rules, judge)
    assert findings[0].status == "not_run"
    assert findings[0].reason.startswith("Not assessed")


def test_value_check_overrules_the_model(samples):
    report = samples["EXP-1002"]  # total claimed 3120
    rule = next(r for r in RULES if r.id == "EXP-011")
    agrees = Judgement(rule_id="EXP-011", reason="looks fine", flagged=False,
                       values=[RecordedValue(label="Receipts total", value="$2,794.50")])  # fmt: skip
    finding = engine.to_finding(rule, report, agrees)
    assert finding.status == "flagged"
    assert finding.decided_by == "model+code"
    assert "2,794.50" in finding.reason and "3,120.00" in finding.reason

    matching = agrees.model_copy(update={"flagged": True, "values": [RecordedValue(label="receipts total",
                                                                                     value="3120")]})  # fmt: skip
    assert engine.to_finding(rule, report, matching).status == "passed"


def test_evidence_without_a_page_is_located(samples):
    report = samples["INC-2001"]
    rule = next(r for r in RULES if r.id == "INC-011")
    judgement = Judgement(rule_id="INC-011", reason="blame", flagged=True,
                          evidence="The picker was careless and not paying attention")  # fmt: skip
    assert engine.to_finding(rule, report, judgement).page == 1


def test_the_cache_key_changes_when_the_findings_format_does(samples, monkeypatch):
    rules = [r for r in RULES if r.id == "EXP-009"]
    before = engine.request_key(samples["EXP-1001"], rules, "offline")
    monkeypatch.setattr(engine, "FINDINGS_VERSION", engine.FINDINGS_VERSION + 1)
    assert engine.request_key(samples["EXP-1001"], rules, "offline") != before


def test_a_flagged_list_rule_names_the_items_that_tripped_it(samples):
    from app.rules import load_rules

    rule = next(r for r in load_rules() if r.id == "VAL-003")
    (finding,) = engine.quick_checks(samples["VAL-3001"], [rule])
    assert finding.status == "flagged"
    assert finding.evidence == "31 Banksia Street, Riverbend: sale_date 2024-10-19"
