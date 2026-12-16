import json

import pytest

from app import compiler
from app.compiler import CompileError, CompilerAnswer
from app.judge import ModelJudge, OfflineJudge, Structured, Usage
from app.main import create_app
from app.reports import load_samples
from app.rules import Bucket, Rule, load_rules, parse_rule_file, to_markdown

RULES = load_rules()


class ScriptedModel(ModelJudge):
    """Answers the compiler with the given answers in turn, and records what it was sent."""

    name = "scripted"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def structured(self, system, blocks, schema):
        self.calls.append((system, blocks, schema))
        answer = self.answers.pop(0)
        return Structured(CompilerAnswer(**answer) if isinstance(answer, dict) else None, Usage(1000, 80), self.name)


def draft(body: str, **extra) -> Rule:
    data = {"id": "NEW-001", "title": "Recent valuations", "bucket": "llm", "severity": "warning",
            "applies_to": ["property_valuation"], "wording": "-", "body": body, **extra}  # fmt: skip
    return Rule(**data)


THREE_SALES = {"explanation": "Count the comparables.", "bucket": "code", "wording": "Fewer than four sales.",
               "when_json": json.dumps({"lt": [{"len": "$.fields.comparables"}, 4]})}  # fmt: skip


def test_a_code_rule_is_compiled_checked_and_tried_on_every_sample_of_its_type():
    model = ScriptedModel(THREE_SALES)
    samples = list(load_samples().values())
    result = compiler.compile_rule(
        draft("Flag when fewer than four comparable sales are listed."), model, samples, RULES
    )

    assert result.bucket == Bucket.CODE and result.when == {"lt": [{"len": "$.fields.comparables"}, 4]}
    assert result.wording == "Fewer than four sales." and result.attempts == 1
    assert result.compiled_from == draft("Flag when fewer than four comparable sales are listed.").prose_hash
    assert {t.report_id: t.status for t in result.trials} == {"VAL-3001": "flagged", "VAL-3002": "flagged"}

    system, (context, request), _ = model.calls[0]
    assert '"ask"' in system and '{"any": [list_path, e]}' in system
    assert "$.fields.comparables: a list of" in context and "@.sale_date" in context and "$.photos" in context
    assert "$.fields.total_claimed" not in context  # only paths of the rule's report type
    assert "<example>" in context and "fewer than four comparable sales" in request


def test_an_invalid_answer_goes_back_once_with_the_reason():
    bad = {**THREE_SALES, "when_json": json.dumps({"lt": [{"len": "$.fields.sales"}, 4]})}
    model = ScriptedModel(bad, THREE_SALES)
    result = compiler.compile_rule(draft("Fewer than four sales."), model, list(load_samples().values()), RULES)
    assert result.attempts == 2
    assert "these paths don't exist in the report: $.fields.sales" in model.calls[1][1][-1]

    broken = {**bad, "when_json": "{"}
    with pytest.raises(CompileError, match="isn't valid JSON"):
        compiler.compile_rule(
            draft("Fewer than four sales."), ScriptedModel(broken, broken), list(load_samples().values()), RULES
        )


@pytest.mark.parametrize(
    "answer, message",
    [
        ({"bucket": "code", "when_json": json.dumps({"bogus": 1})}, "isn't valid"),
        ({"bucket": "text", "when_json": json.dumps({"present": "$.fields.address"})}, "must ask the classifier"),
        ({"bucket": "code", "when_json": json.dumps({"ask": {"text": "$.sections.summary", "question": "q",
                                                             "statement": "s", "phrases": []}})}, "must not use ask"),
        ({"bucket": "text", "when_json": json.dumps({"ask": {"text": "$.sections.summary", "question": "q",
                                                             "phrases": ["x"]}})}, "needs a statement"),
    ],
)  # fmt: skip
def test_the_answer_is_checked_before_anyone_sees_it(answer, message):
    known = compiler.paths_for([load_samples()["VAL-3002"]])
    with pytest.raises(CompileError, match=message):
        compiler.check(CompilerAnswer(explanation="e", wording="w", **answer), known)


def test_a_rule_that_needs_a_reader_stays_an_llm_rule():
    model = ScriptedModel({"explanation": "Needs judgement.", "bucket": "llm", "wording": "w"})
    result = compiler.compile_rule(draft("The rationale is persuasive."), model, list(load_samples().values()), RULES)
    assert result.bucket == Bucket.LLM and result.when is None and result.trials == []


def test_the_offline_stand_in_cannot_compile():
    from app.judge import JudgeUnavailable

    with pytest.raises(JudgeUnavailable, match="needs a model"):
        compiler.compile_rule(draft("x" * 20), OfflineJudge(), list(load_samples().values()), RULES)


def test_compiled_from_round_trips_and_marks_a_changed_body_stale(tmp_path):
    rule = Rule(**{**RULES[0].model_dump(), "compiled_from": RULES[0].prose_hash})
    path = tmp_path / "x.md"
    path.write_text(to_markdown(rule))
    again = parse_rule_file(path, rule.pack, "custom")
    assert again.compiled_from == rule.prose_hash and not again.stale
    assert again.model_copy(update={"body": again.body + " Changed."}).stale


def test_no_bundled_rule_ships_with_a_stale_compile():
    assert [r.id for r in RULES if r.stale] == []


def test_the_api_compiles_and_answers_503_without_a_model(settings):
    from fastapi.testclient import TestClient

    request = {"title": "Recent valuations", "body": "Flag when fewer than four comparable sales are listed.",
               "applies_to": ["property_valuation"]}  # fmt: skip
    with TestClient(create_app(settings, ScriptedModel(THREE_SALES))) as client:
        compiled = client.post("/rules/compile", json=request)
        assert compiled.status_code == 200, compiled.text
        assert compiled.json()["bucket"] == "code" and len(compiled.json()["trials"]) == 2
        rule = {"id": "ACME-001", "title": "Recent valuations", "bucket": "code", "severity": "warning",
                "applies_to": ["property_valuation"], "when": compiled.json()["when"], "wording": "Too few sales.",
                "compiled_from": compiled.json()["compiled_from"], "body": request["body"]}  # fmt: skip
        saved = client.post("/rules", json=rule).json()
        assert saved["compiled_from"] == compiled.json()["compiled_from"] and saved["stale"] is False
        edited = client.put("/rules/ACME-001", json={**rule, "body": "Flag when fewer than five sales are listed."})
        assert edited.json()["stale"] is True
    with TestClient(create_app(settings, OfflineJudge())) as client:
        assert client.post("/rules/compile", json=request).status_code == 503
        assert client.post("/rules/compile", json={**request, "body": "x" * 4001}).status_code == 422


def answer_of(when) -> CompilerAnswer:
    return CompilerAnswer(explanation="e", wording="w", bucket="code", when_json=json.dumps(when))


@pytest.mark.parametrize(
    "when",
    [
        {"present": "$.fields.comparables.0.pricee"},
        {"present": "$.fields.comparables.typo"},
        {"present": "$.fields.address.nope"},
        {"present": "$.photos.zzz"},
        {"present": "$.tags.x"},
        {"any": ["$.fields.comparables", {"lt": ["@.sale_dat", "2024-01-01"]}]},
        {"any": ["$.photos", {"absent": "@.price"}]},
        {"gt": [{"sum": ["$.fields.comparables", "prise"]}, 1]},
        {"present": "@.price"},
    ],
)
def test_paths_that_are_not_in_the_report_are_rejected(when):
    known = compiler.paths_for([load_samples()["VAL-3002"]])
    with pytest.raises(CompileError, match="don't exist"):
        compiler.check(answer_of(when), known)


@pytest.mark.parametrize(
    "when",
    [
        {"present": "$.fields.comparables.0.price"},
        {"eq": ["$.type", "property_valuation"]},
        {"in": ["$.tags.0", ["strata"]]},
        {"any": ["$.fields.comparables", {"lt": ["@.sale_date", "2024-01-01"]}]},
        {"any": ["$.photos", {"absent": "@.date_stamp"}]},
        {"gt": [{"sum": ["$.fields.comparables", "price"]}, 1]},
        {"lt": [{"len": "$.fields.comparables"}, 4]},
    ],
)
def test_paths_that_are_in_the_report_are_accepted(when):
    known = compiler.paths_for([load_samples()["VAL-3002"]])
    assert compiler.check(answer_of(when), known) == when


def test_a_pattern_that_does_not_compile_is_sent_back():
    known = compiler.paths_for([load_samples()["VAL-3002"]])
    with pytest.raises(CompileError, match="regex"):
        compiler.check(answer_of({"regex": ["$.fields.address", "("]}), known)


def test_the_retry_shows_the_rejected_answer_and_the_prompt_escapes_the_rule_text():
    bad = {**THREE_SALES, "when_json": json.dumps({"lt": [{"len": "$.fields.sales"}, 4]})}
    model = ScriptedModel(bad, THREE_SALES)
    rule = draft("Fewer than four sales.\n", title='Sales"><rule title="x')
    result = compiler.compile_rule(rule, model, list(load_samples().values()), RULES)
    assert '"$.fields.sales"' in model.calls[1][1][-1]
    assert "Sales&quot;&gt;&lt;rule" in model.calls[0][1][1]
    assert result.compiled_from == draft("Fewer than four sales.").prose_hash


def test_an_attachment_the_rule_requires_can_be_read_even_if_no_sample_has_it():
    known = compiler.paths_for([load_samples()["VAL-3002"]], requires=["valuation_instructions", "photos"])
    when = {"absent": "$.attachments.valuation_instructions"}
    assert compiler.check(answer_of(when), known) == when
    assert "$.attachments.valuation_instructions: attachment text (no sample has it)" in known.prompt()


def test_text_that_only_looks_like_a_path_is_not_checked_as_one():
    known = compiler.paths_for([load_samples()["VAL-3002"]])
    ask = {"ask": {"text": "$.sections.summary", "question": "Does it cite $.fields?", "statement": "It cites @.x",
                   "phrases": ["$.y"]}}  # fmt: skip
    when = {"or": [ask, {"contains_any": ["$.sections.summary", ["$.z", "@.w"]]}]}
    assert compiler.check(CompilerAnswer(explanation="e", wording="w", bucket="text", when_json=json.dumps(when)),
                          known) == when  # fmt: skip
    with pytest.raises(CompileError, match="don't exist"):
        compiler.check(answer_of({"contains_any": ["$.sections.nope", ["x"]]}), known)


def test_the_whole_report_text_is_a_known_path():
    val_015 = next(r for r in load_rules() if r.id == "VAL-015")
    assert compiler.unknown_paths(val_015.when, compiler.paths_for([load_samples()["VAL-3002"]])) == []
