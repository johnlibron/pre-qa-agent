import pytest

from app import engine
from app.classifier import DEFAULT_MODEL_DIR, NliClassifier, PhraseClassifier, make_classifier
from app.expr import asks
from app.reports import load_samples
from app.rules import Bucket, load_rules

HAS_MODEL = all((DEFAULT_MODEL_DIR / f).is_file() for f in ("config.json", "tokenizer.json", "model_quantized.onnx"))
needs_model = pytest.mark.skipif(not HAS_MODEL, reason="run python -m app.download_model to test the NLI model")


def test_every_classifier_question_has_a_statement_for_the_model():
    for rule in load_rules():
        if rule.bucket == Bucket.TEXT:
            assert all(a.get("statement") for a in asks(rule.when)), rule.id


def test_auto_falls_back_to_phrases_without_the_model(tmp_path):
    assert make_classifier("auto", tmp_path).name == "phrases"
    with pytest.raises(FileNotFoundError, match="download_model"):
        make_classifier("nli", tmp_path)
    with pytest.raises(ValueError):
        make_classifier("bogus", tmp_path)


def test_the_phrase_matcher_records_what_it_matched():
    answer = PhraseClassifier().ask("Dinner and wine", {"question": "Alcohol?", "phrases": ["wine", "beer"]})
    assert (answer.probability, answer.matched, answer.engine) == (0.7, ("wine",), "phrases")


@needs_model
def test_the_model_answers_by_entailment_and_names_itself():
    nli = NliClassifier(DEFAULT_MODEL_DIR)
    spec = {"question": "Alcohol?", "statement": "The description mentions alcohol.", "phrases": []}
    assert nli.ask("Dinner and wine with the client", spec).probability > 0.9
    assert nli.ask("Hotel, 4 nights", spec).probability < 0.1
    assert nli.ask("Hotel", spec).engine == "nli:nli-deberta-v3-base"
    assert nli.ask("", spec).probability == 0.02


@needs_model
def test_the_model_and_the_phrases_agree_on_every_sample():
    rules = [r for r in load_rules() if r.bucket == Bucket.TEXT]
    nli, phrases = NliClassifier(DEFAULT_MODEL_DIR), PhraseClassifier()
    for report in load_samples().values():
        runnable, _ = engine.select(rules, report)
        by_model = {f.rule_id: f.status for f in engine.quick_checks(report, runnable, nli)}
        by_phrases = {f.rule_id: f.status for f in engine.quick_checks(report, runnable, phrases)}
        assert by_model == by_phrases, report.id
