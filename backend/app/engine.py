"""The evaluation pipeline: select rules in code, decide what code can, batch the rest for the model.

Order of work for one report:

1. **Select** rules by report type and tags. A rule whose required attachment is missing is listed
   as "could not run", with the reason, instead of being dropped.
2. **Quick checks**: code rules and text rules are decided at once, with no model call.
3. **Plan**: the LLM rules are split into batches (by count and by size of rule text).
4. **Judge** each batch. A rule the model leaves out is asked once more on its own; still missing
   means "not assessed". Value checks then settle verdicts from the figures the model recorded.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field

from app import classifier, expr
from app.judge import Judgement, JudgementModel, JudgeUnavailable, RecordedValue, Usage, cost_usd
from app.reports import Report
from app.rules import Bucket, Rule

Status = Literal["flagged", "passed", "not_run"]
DecidedBy = Literal["code", "classifier", "model", "model+code", "offline", "offline+code"]


class ClassifierAnswer(BaseModel):
    question: str
    probability: float
    matched: list[str]
    engine: str = "phrases"
    passage: str = Field("", description="The passage that answered yes, when the text was read in pieces.")


class Finding(BaseModel):
    rule_id: str
    title: str
    bucket: Bucket
    severity: str
    pack: str
    status: Status
    message: str
    reason: str = ""
    page: int | None = None
    evidence: str = ""
    values: list[RecordedValue] = Field(default_factory=list)
    decided_by: DecidedBy | None = None
    verdict: Literal["manual_review", "no_concern"] | None = None
    classifier: list[ClassifierAnswer] = Field(default_factory=list)
    # asked of the model but not answered (a failed batch): holds the release whatever the gate settings
    unanswered: bool = False


def _clip(text: str, limit: int = 500) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _finding(rule: Rule, report: Report, status: Status, **extra) -> Finding:
    page = extra.pop("page", None) or report.page_of_section(rule.section)
    message = rule.wording if status == "flagged" else rule.title
    return Finding(
        rule_id=rule.id,
        title=rule.title,
        bucket=rule.bucket,
        severity=rule.severity,
        pack=rule.pack,
        status=status,
        message=message,
        page=page,
        **extra,
    )


def not_answered(rule: Rule, report: Report, reason: str) -> Finding:
    """The card for a rule the model was asked about but didn't answer."""
    return _finding(rule, report, "not_run", reason=reason, unanswered=True)


def _missing_reason(missing: list[str], report: Report) -> str:
    parts = []
    attachments = [name for name in missing if name != "photos"]
    if attachments:
        parts.append(f"Needs the {', '.join(attachments)} attachment, which this report doesn't carry.")
    if "photos" in missing:
        parts.append(
            "Needs site photos with a readable date stamp: none could be read (is Tesseract installed?)."
            if report.photos
            else "Needs site photos, which this report doesn't carry."
        )
    return " ".join(parts)


def select(rules: list[Rule], report: Report) -> tuple[list[Rule], list[Finding]]:
    """Rules that apply to this report, and the ones that apply but lack an attachment."""
    available = report.available_inputs()
    runnable, not_run = [], []
    for rule in rules:
        if not rule.applies(report.type, report.tags, report.client):
            continue
        missing = [name for name in rule.requires if name not in available]
        if missing:
            reason = _missing_reason(missing, report)
            not_run.append(_finding(rule, report, "not_run", reason=reason))
        else:
            runnable.append(rule)
    return runnable, not_run


def quick_checks(
    report: Report, rules: list[Rule], text_classifier: classifier.Classifier | None = None
) -> list[Finding]:
    """Decide every code and text rule. No LLM call; the text classifier runs locally."""
    data = report.data()
    findings = []
    for rule in rules:
        if rule.bucket == Bucket.LLM:
            continue
        asker = classifier.RecordingAsker(text_classifier)
        try:
            flagged = bool(expr.evaluate(rule.when, data, asker))
        except (TypeError, ValueError) as error:
            findings.append(_finding(rule, report, "not_run", reason=f"The check couldn't read the data: {error}"))
            continue
        evidence = _matching_items(rule.when, data) if flagged else ""
        answers = [ClassifierAnswer(question=a.question, probability=a.probability, matched=list(a.matched),
                                    engine=a.engine, passage=_clip(a.passage)) for a in asker.answers]  # fmt: skip
        findings.append(
            _finding(
                rule,
                report,
                "flagged" if flagged else "passed",
                decided_by="classifier" if rule.bucket == Bucket.TEXT else "code",
                classifier=answers,
                evidence=evidence,
            )
        )
    return findings


_LABEL_KEYS = ("caption", "address", "name", "description", "id")


def _plain(value: object) -> str:
    """str(), with whole numbers written without their ".0" (in lists and dicts too), as the browser's copy
    writes them."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return "[" + ", ".join(_plain_item(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_plain_item(k)}: {_plain_item(v)}" for k, v in value.items()) + "}"
    return str(value)


def _plain_item(value: object) -> str:
    return repr(value) if isinstance(value, str) else _plain(value)


def _matching_items(when: dict, data: dict) -> str:
    """For an ``any`` rule, the list items that tripped it, each named with the fields the test read:
    "Garage wall: date_stamp 2025-03-04". Empty for other rules."""
    if isinstance(when, dict) and list(when) == ["and"]:  # the first list test inside an and
        when = next((e for e in when["and"] if isinstance(e, dict) and list(e) == ["any"]), None)
    if not (isinstance(when, dict) and list(when) == ["any"]):
        return ""
    path, test = when["any"]
    fields = list(dict.fromkeys(re.findall(r"@\.([A-Za-z0-9_]+)", json.dumps(test))))
    lines = []
    for item in expr.resolve(path, data) or []:
        try:
            if not expr.evaluate(test, data, None, item) or not isinstance(item, dict):
                continue
        except (TypeError, ValueError):
            continue
        label = next((_plain(item[k]) for k in _LABEL_KEYS if item.get(k)), "")
        read = ", ".join(f"{f} {_plain(item.get(f))}" for f in fields if f in item)
        lines.append(f"{label}: {read}" if label else read)
    return "; ".join(lines)[:500]


def plan_batches(rules: list[Rule], max_rules: int, max_chars: int) -> list[list[str]]:
    batches: list[list[str]] = []
    current: list[str] = []
    size = 0
    for rule in (r for r in rules if r.bucket == Bucket.LLM):
        length = len(rule.title) + len(rule.body)
        if current and (len(current) >= max_rules or size + length > max_chars):
            batches.append(current)
            current, size = [], 0
        current.append(rule.id)
        size += length
    if current:
        batches.append(current)
    return batches


def _number(text: str) -> float | None:
    found = re.search(r"-?\d[\d,]*(?:\.\d+)?", text)
    return float(found.group(0).replace(",", "")) if found else None


def _apply_value_check(
    rule: Rule, report: Report, judgement: Judgement, reader: str = "the model"
) -> tuple[Judgement, bool]:
    check = rule.value_check
    if check is None:
        return judgement, False
    recorded = next((v for v in judgement.values if v.label.lower() == check.label.lower()), None)
    expected = expr.resolve(check.path, report.data())
    if recorded is None or expected is None:
        return judgement, False
    read = _number(recorded.value)
    if read is None:
        return judgement, False
    try:
        expected = float(expected)
    except (TypeError, ValueError):  # the data on file isn't a number (a report analysed past validation)
        return judgement, False
    if abs(read - expected) <= check.tolerance:
        reason = f"{check.label} as read by {reader} ({read:,.2f}) matches the data on file."
        return judgement.model_copy(update={"flagged": False, "reason": reason}), True
    reason = f"{check.label} as read by {reader} is {read:,.2f}, but the data on file says {expected:,.2f}."
    return judgement.model_copy(update={"flagged": True, "reason": reason}), True


def to_finding(rule: Rule, report: Report, judgement: Judgement, offline: bool = False) -> Finding:
    """``offline`` marks a verdict from the keyless stand-in, so no card claims a model judged it."""
    reader = "the offline stand-in" if offline else "the model"
    judgement, by_code = _apply_value_check(rule, report, judgement, reader)
    judged_by = "offline" if offline else "model"
    page = judgement.page if judgement.page and 1 <= judgement.page <= len(report.sections) else None
    if judgement.evidence and not report.contains_quote(judgement.evidence):
        # A guardrail against invented quotes: only text that is really in the report is shown as evidence.
        judgement = judgement.model_copy(update={
            "evidence": "",
            "reason": f"{judgement.reason} (The quote {reader} gave isn't in the report, so it isn't shown.)",
        })  # fmt: skip
        page = None
    return _finding(
        rule,
        report,
        "flagged" if judgement.flagged else "passed",
        reason=judgement.reason,
        page=page or report.page_of(judgement.evidence),
        evidence=judgement.evidence,
        values=judgement.values,
        decided_by=f"{judged_by}+code" if by_code else judged_by,
        verdict="manual_review" if judgement.flagged else "no_concern",
    )


class BatchResult(BaseModel):
    findings: list[Finding]
    model: str
    fallback: str | None = Field(None, description="Why the fallback model answered instead, when it did.")
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0
    cached: bool = False


class Judged(NamedTuple):
    findings: list[Finding]
    usage: Usage
    model: str  # the model that answered: the fallback's name when it stood in
    cost_usd: float
    fallback: str = ""  # why the fallback answered, when it did
    mixed: bool = False  # both models answered some of it: not one model's result, so not cached


def judge_batch(report: Report, rules: list[Rule], judge: JudgementModel) -> Judged:
    by_id = {r.id: r for r in rules}
    usage = Usage()
    result = judge.judge(report, rules)
    usage.add(result.usage)
    cost = cost_usd(result.model if result.fallback else judge.name, result.usage)
    fallback = result.fallback
    model = result.model or judge.name
    got = {j.rule_id: j for j in result.judgements if j.rule_id in by_id}
    answered_by = dict.fromkeys(got, result.model if result.fallback else judge.name)

    unavailable: dict[str, str] = {}
    missing = [rid for rid in by_id if rid not in got]
    for rule_id in missing:
        try:
            retry = judge.judge(report, [by_id[rule_id]])
        except JudgeUnavailable as error:
            # asking again for the others would only wait out the same timeout or quota
            unavailable = {rid: str(error) for rid in missing if rid not in got}
            break
        usage.add(retry.usage)
        cost += cost_usd(retry.model if retry.fallback else judge.name, retry.usage)
        if retry.fallback and not fallback:
            fallback, model = retry.fallback, retry.model
        got.update({j.rule_id: j for j in retry.judgements if j.rule_id == rule_id})
        if rule_id in got:
            answered_by[rule_id] = retry.model if retry.fallback else judge.name

    findings = []
    for rule in rules:
        if rule.id in got:
            findings.append(to_finding(rule, report, got[rule.id], offline=answered_by[rule.id] == "offline"))
        elif rule.id in unavailable:
            reason = f"The model couldn't be asked again: {unavailable[rule.id]}"
            findings.append(_finding(rule, report, "not_run", reason=f"Not assessed: {reason}"))
        else:
            reason = "The model declined this batch." if result.refused else "The model didn't assess it, twice."
            findings.append(_finding(rule, report, "not_run", reason=f"Not assessed: {reason}"))
    return Judged(findings, usage, model, cost, fallback, mixed=len(set(answered_by.values())) > 1)


# Bump when the shape or wording of findings changes, so cached results from older code aren't replayed.
FINDINGS_VERSION = 5


def request_key(report: Report, rules: list[Rule], model: str) -> str:
    payload = {
        "version": FINDINGS_VERSION,
        "report": report.model_dump(exclude={"note", "title"}),
        "rules": [[r.id, r.prose_hash, r.model_dump_json(exclude={"body"})] for r in rules],
        "model": model,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
