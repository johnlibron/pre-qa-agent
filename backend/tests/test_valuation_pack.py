import pytest

from app import engine
from app.documents import tesseract_version
from app.judge import OfflineJudge
from app.rules import Bucket, load_rules

RULES = load_rules()
OCR = tesseract_version() is not None


def review(report):
    runnable, not_run = engine.select(RULES, report)
    findings = engine.quick_checks(report, runnable)
    llm = {r.id: r for r in runnable if r.bucket == Bucket.LLM}
    batches = engine.plan_batches(list(llm.values()), max_rules=3, max_chars=24000)
    assert len(batches) == -(-len(llm) // 3)
    for batch in batches:
        judged, _, _ = engine.judge_batch(report, [llm[i] for i in batch], OfflineJudge())
        findings += judged
    return {f.rule_id: f for f in findings}, not_run


@pytest.mark.skipif(not OCR, reason="Tesseract isn't installed: the photo stamps can't be read")
def test_the_worst_case_valuation_fails_every_check_through_every_bucket(service, samples):
    findings, not_run = review(service.prepared(samples["VAL-3001"]))
    pack = {r.id for r in RULES if r.pack == "property-valuation"}
    assert not not_run
    assert set(findings) == pack
    assert all(f.status == "flagged" for f in findings.values())
    decided = {f.rule_id: f.decided_by for f in findings.values()}
    assert decided["VAL-001"] == "code"
    assert decided["VAL-007"] == "classifier"
    assert decided["VAL-009"] == "offline"
    assert decided["VAL-008"] == decided["VAL-012"] == "offline+code"
    assert "985,000.00, but the data on file says 958,000.00" in findings["VAL-012"].reason
    assert "612.00, but the data on file says 650.00" in findings["VAL-008"].reason
    assert findings["VAL-015"].decided_by == "classifier"
    assert findings["VAL-015"].evidence == "Garage wall, damp staining: date_stamp 2025-03-04"


def test_without_ocr_the_typed_transcripts_stand_in_and_the_photo_check_says_why_it_could_not_run(
    service, samples, monkeypatch
):
    monkeypatch.setattr("app.documents.tesseract_version", lambda: None)
    report = service.prepared(samples["VAL-3001"])
    assert "$18,000" in report.attachments["strata_report"]  # page 2 is a scan: the typed text is kept
    findings, not_run = review(report)
    assert [f.rule_id for f in not_run] == ["VAL-015"]
    assert "Tesseract" in not_run[0].reason
    assert all(f.status == "flagged" for f in findings.values())


@pytest.mark.skipif(not OCR, reason="Tesseract isn't installed: the photo stamps can't be read")
def test_the_sound_valuation_passes_and_lists_what_could_not_run(service, samples):
    findings, not_run = review(service.prepared(samples["VAL-3002"]))
    assert {f.rule_id for f in not_run} == {"VAL-008", "VAL-011", "VAL-014"}
    assert all(f.status == "passed" for f in findings.values())
    assert findings["VAL-012"].decided_by == "offline+code"
    assert findings["VAL-015"].status == "passed"
