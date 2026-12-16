import pytest

from app import engine
from app.classifier import DEFAULT_MODEL_DIR, NliClassifier, PhraseClassifier, passages
from app.reports import Photo
from app.rules import load_rules

VAL_015 = next(r for r in load_rules() if r.id == "VAL-015")
EXPLAINED = (
    "The garage photo was taken at the previous inspection on 4 March 2025; the damp staining was unchanged on the day."
)


def stamped(samples, explanation: str | None = None):
    report = samples["VAL-3001"].model_copy(deep=True)
    day = report.fields["inspection_date"]
    report.photos = [
        Photo(id="front", caption="Front elevation", date_stamp=day),
        Photo(id="garage", caption="Garage wall, damp staining", date_stamp="2025-03-04"),
    ]
    if explanation:
        report.sections[-1].body += "\n\n" + explanation
    return report


def check(report, classifier=None):
    runnable, not_run = engine.select([VAL_015], report)
    assert not not_run
    return engine.quick_checks(report, runnable, classifier)[0]


def test_a_photo_from_another_day_is_flagged_when_nothing_explains_it(samples):
    finding = check(stamped(samples))
    assert finding.status == "flagged" and finding.decided_by == "classifier"
    assert finding.evidence == "Garage wall, damp staining: date_stamp 2025-03-04"
    assert finding.classifier[0].probability < 0.5 and finding.classifier[0].passage == ""


def test_a_written_explanation_clears_it_and_the_card_quotes_it(samples):
    explained = "The rear photo was taken two days after the inspection, once the weather cleared."
    finding = check(stamped(samples, explained))
    assert finding.status == "passed"
    answer = finding.classifier[0]
    assert answer.probability >= 0.5 and answer.passage == explained


def test_a_plain_stock_phrase_clears_it_without_asking(samples):
    finding = check(stamped(samples, EXPLAINED))
    assert finding.status == "passed" and finding.classifier == []


def test_photos_all_from_the_inspection_never_ask_the_classifier(samples):
    report = stamped(samples)
    report.photos = report.photos[:1]
    finding = check(report)
    assert finding.status == "passed" and finding.classifier == []


def test_the_whole_report_is_one_text_for_questions_whose_answer_can_be_anywhere(samples):
    report = stamped(samples, EXPLAINED)
    text = report.data()["text"]
    assert text.startswith(report.sections[0].body.strip()) and text.endswith(EXPLAINED)


def test_long_text_is_read_a_passage_at_a_time():
    long = "\n\n".join(["Nothing relevant here at all."] * 60 + ["The camera's date was wrong on the day."])
    assert all(len(p) <= 1200 for p in passages(long)) and len(passages(long)) == 61
    one_paragraph = " ".join(["A sentence."] * 300)
    pieces = passages(one_paragraph)
    assert len(pieces) == 3 and all(p.endswith(".") for p in pieces)

    nli = NliClassifier.__new__(NliClassifier)
    nli.name, nli._fallback = "nli:test", PhraseClassifier()
    nli.entailment = lambda premise, statement: 0.93 if "camera" in premise else 0.04
    spec = {"question": "q", "statement": "s", "phrases": [], "passages": True}
    answer = nli.ask(long, spec)
    assert answer.probability == 0.93 and answer.passage == "The camera's date was wrong on the day."
    assert nli.ask("Nothing relevant.", spec).passage == ""


def test_a_rule_that_asks_about_the_whole_text_still_reads_it_whole():
    """One passage can say yes while the whole says no ("does the root cause stop at the worker?")."""
    systemic = "\n\n".join(["Training lapsed, the interlock was bypassed and the shift was short-staffed."] * 20)
    text = systemic + "\n\nThe operator made a mistake and reached in without isolating the machine."
    assert len(text) > 1200
    nli = NliClassifier.__new__(NliClassifier)
    nli.name, nli._fallback = "nli:test", PhraseClassifier()
    seen = []
    nli.entailment = lambda premise, statement: (
        seen.append(premise) or (0.96 if premise.startswith("The operator") else 0.01)
    )
    answer = nli.ask(text, {"question": "q", "statement": "s", "phrases": []})
    assert seen == [text] and answer.probability == 0.01 and answer.passage == ""


REASSURING = [
    "Every photo was taken on the inspection date.",
    "No photo was taken before the inspection; all are current.",
    "The camera's date stamp matches the inspection day for all photos.",
    "Comparable sale photos from the previous inspection of 12 Smith St are not relied on.",
]


@pytest.mark.parametrize("text", REASSURING)
def test_text_that_only_reassures_does_not_clear_it(samples, text):
    assert check(stamped(samples, text)).status == "flagged"


nli_model = pytest.mark.skipif(not DEFAULT_MODEL_DIR.exists(), reason="the NLI model isn't downloaded")


@nli_model
@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("The rear photo was taken two days after the inspection, once the weather cleared.", "passed"),
        ("The camera's clock was set to the wrong year, so the date stamps are a year out.", "passed"),
        *[(t, "flagged") for t in REASSURING],
    ],
)
def test_the_real_model_tells_an_explanation_from_reassurance(samples, text, status):
    assert check(stamped(samples, text), NliClassifier(DEFAULT_MODEL_DIR)).status == status


def test_a_long_passage_is_clipped_with_an_ellipsis(samples):
    paragraph = "The rear photo was taken two days after the inspection. " + "More words follow here. " * 40
    nli = NliClassifier.__new__(NliClassifier)
    nli.name, nli._fallback = "nli:test", PhraseClassifier()
    nli.entailment = lambda premise, statement: 0.9 if "rear photo" in premise else 0.01
    passage = check(stamped(samples, paragraph), nli).classifier[0].passage
    assert len(passage) <= 500 and passage.endswith("…")
