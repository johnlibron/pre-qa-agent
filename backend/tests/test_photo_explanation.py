from app import engine
from app.classifier import NliClassifier, PhraseClassifier, passages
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
    explained = "The rear photo was taken after the inspection, when the weather cleared."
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
    spec = {"question": "q", "statement": "s", "phrases": []}
    answer = nli.ask(long, spec)
    assert answer.probability == 0.93 and answer.passage == "The camera's date was wrong on the day."
    assert nli.ask("Nothing relevant.", spec).passage == ""
