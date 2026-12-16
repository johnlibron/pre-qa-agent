"""The rule compiler: a rule written in words becomes the expression code runs.

A person writes the rule's body in plain words, the way the bundled rules are written. The model
is shown the expression language, the real field paths of the report types the rule applies to,
and a few bundled rules with their expressions as worked examples. It answers with the bucket it
thinks fits (``code``, ``text``, or ``llm`` when only a reader can decide), the expression and the
card wording. Code then checks the answer: the expression must validate, read only paths that
exist, and, for a text rule, ask the classifier. A failure goes back to the model once with the
error. The result is tried on every sample of the rule's report types, so the author sees what it
would flag before saving.

Nothing is saved here: the author reviews the expression and saves the rule. A saved rule records
``compiled_from``, the hash of the body it was compiled from; when the body changes, the rule is
marked stale until it is compiled again, and a test keeps stale compiles out of the bundled packs.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app import engine, expr
from app.judge import JudgeUnavailable, ModelJudge, Usage
from app.reports import Report
from app.rules import Bucket, Rule

GRAMMAR = expr.__doc__.split("\n\n", 1)[1].strip()

SYSTEM_PROMPT = f"""\
You turn compliance rules written in plain words into expressions that code can run against a \
report. The report is JSON, and the expression language is JSON too:

{GRAMMAR}

Choose the bucket:
- "code" when the rule can be decided from the report's data alone (dates, amounts, counts, \
whether a field is filled in). No `ask`.
- "text" when part of it is a yes/no question about one piece of free text. Use `ask` with \
`text` (the path), `question` (shown to the reviewer), `statement` (a plain claim the text would \
make if the answer were yes; a classifier tests whether the text entails it) and `phrases` (words \
that suggest yes, for the fallback matcher).
- "llm" when deciding needs a reader to weigh the whole report. Then leave `when_json` empty.

The expression is true when the rule should FLAG the report. Use only the paths listed for the \
report type. Write `wording` as the card a reviewer sees when it flags: one plain sentence saying \
what is wrong. Explain your reading in `explanation`, in one or two sentences, before the rest.\
"""


class CompilerAnswer(BaseModel):
    explanation: str = Field(description="How you read the rule, in one or two sentences.")
    bucket: Literal["code", "text", "llm"]
    when_json: str = Field("", description="The expression as a JSON string, or empty for llm.")
    wording: str = Field(description="The card text when the rule flags.")


class Trial(BaseModel):
    report_id: str
    title: str
    status: str
    reason: str = ""


class Compiled(BaseModel):
    bucket: Bucket
    when: Any = None
    wording: str
    explanation: str
    compiled_from: str
    trials: list[Trial]
    model: str
    input_tokens: int
    output_tokens: int
    attempts: int


class CompileError(ValueError):
    pass


def paths_for(reports: list[Report]) -> dict[str, str]:
    """Every path a rule can read in these reports, with an example value."""
    found: dict[str, str] = {}

    def walk(prefix: str, value: Any) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(f"{prefix}.{key}", inner)
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            found.setdefault(prefix, f"a list of {len(value)} items; inside any/all use:")
            for key, inner in value[0].items():
                found.setdefault(f"  @.{key}", json.dumps(inner)[:60])
        else:
            found.setdefault(prefix, json.dumps(value)[:60])

    for report in reports:
        data = report.data()
        walk("$.fields", data["fields"])
        for section_id, body in data["sections"].items():
            found.setdefault(f"$.sections.{section_id}", json.dumps(body[:50] + "…"))
        for name in data["attachments"]:
            found.setdefault(f"$.attachments.{name}", "attachment text")
        found.setdefault("$.tags", json.dumps(report.tags))
    found.setdefault("$.photos", 'a list of photos; inside any/all use: @.caption, @.date_stamp ("YYYY-MM-DD" or null)')
    return found


def _known_path(path: str, known: dict[str, str]) -> bool:
    if path.startswith("@"):
        return True
    root = re.sub(r"\.\d+(?=\.|$)", "", path)
    return any(k == root or k.startswith(root + ".") or root.startswith(k + ".") for k in known)


def _paths_in(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node] if node.startswith("$.") else []
    if isinstance(node, dict):
        return [p for v in node.values() for p in _paths_in(v)]
    if isinstance(node, list):
        return [p for v in node for p in _paths_in(v)]
    return []


def check(answer: CompilerAnswer, known: dict[str, str]) -> Any:
    """The parsed expression, or a CompileError saying what's wrong with it."""
    if answer.bucket == "llm":
        return None
    try:
        when = json.loads(answer.when_json)
    except json.JSONDecodeError as error:
        raise CompileError(f"when_json isn't valid JSON: {error}") from error
    try:
        expr.validate(when)
    except (TypeError, ValueError) as error:
        raise CompileError(f"the expression isn't valid: {error}") from error
    unknown = [p for p in _paths_in(when) if not _known_path(p, known)]
    if unknown:
        raise CompileError(f"these paths don't exist in the report: {', '.join(unknown)}")
    asks = expr.asks(when)
    if answer.bucket == "text" and not asks:
        raise CompileError("a text rule must ask the classifier at least once")
    if answer.bucket == "code" and asks:
        raise CompileError("a code rule must not use ask; call it a text rule")
    if answer.bucket == "text" and any(not a.get("statement") for a in asks):
        raise CompileError("every ask needs a statement for the classifier")
    return when


def examples(rules: list[Rule], limit: int = 3) -> str:
    picked = [r for r in rules if r.bucket == Bucket.TEXT][:1] + [r for r in rules if r.bucket == Bucket.CODE][:2]
    return "\n\n".join(
        f'<example>\n<rule title="{r.title}">\n{r.body}\n</rule>\n<answer bucket="{r.bucket}">\n'
        f"{json.dumps(r.when)}\nwording: {r.wording}\n</answer>\n</example>"
        for r in picked[:limit]
    )


def compile_rule(draft: Rule, judge: ModelJudge, reports: list[Report], bundled: list[Rule], text_classifier=None):
    if not isinstance(judge, ModelJudge):
        raise JudgeUnavailable(
            "The rule compiler needs a model. Set PREQA_MODEL to ollama:<model>, gemini:<model> or a Claude model."
        )
    for_type = [r for r in reports if r.type in draft.applies_to]
    if not for_type:
        raise CompileError(f"there's no sample report of type {', '.join(draft.applies_to)} to take field paths from")
    known = paths_for(for_type)
    same_type = [r for r in bundled if set(r.applies_to) & set(draft.applies_to)] or bundled
    paths_text = "\n".join(f"{path}: {example}" for path, example in known.items())
    blocks = [
        f'<paths report_type="{", ".join(draft.applies_to)}">\n{paths_text}\n</paths>\n\n{examples(same_type)}',
        f'Compile this rule.\n<rule title="{draft.title}">\n{draft.body}\n</rule>',
    ]
    usage, attempts, error = Usage(), 0, None
    while attempts < 2:
        attempts += 1
        result = judge.structured(SYSTEM_PROMPT, blocks, CompilerAnswer)
        usage.add(result.usage)
        answer = result.parsed
        if not isinstance(answer, CompilerAnswer):
            error = CompileError("the model's answer didn't fit the schema")
        else:
            try:
                when = check(answer, known)
                break
            except CompileError as caught:
                error = caught
        blocks = [*blocks[:2], f"Your answer was rejected: {error}. Answer again, fixing that."]
    else:
        raise error or CompileError("the model gave no answer")

    bucket = Bucket(answer.bucket)
    trials = []
    if bucket != Bucket.LLM:
        rule = draft.model_copy(update={"bucket": bucket, "when": when, "wording": answer.wording or draft.wording,
                                        "value_check": None, "offline": None, "disabled": False})  # fmt: skip
        for report in for_type:
            if not rule.applies(report.type, report.tags):
                trials.append(Trial(report_id=report.id, title=report.title, status="doesn't apply"))
                continue
            runnable, not_run = engine.select([rule], report)
            finding = not_run[0] if not_run else engine.quick_checks(report, runnable, text_classifier)[0]
            trials.append(Trial(report_id=report.id, title=report.title, status=finding.status,
                                reason=finding.evidence or finding.reason))  # fmt: skip
    return Compiled(
        bucket=bucket,
        when=when,
        wording=answer.wording or draft.wording,
        explanation=answer.explanation,
        compiled_from=draft.prose_hash,
        trials=trials,
        model=judge.name,
        input_tokens=usage.input_tokens + usage.cache_read_tokens,
        output_tokens=usage.output_tokens,
        attempts=attempts,
    )
