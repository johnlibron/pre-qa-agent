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
from dataclasses import dataclass, field
from html import escape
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


@dataclass
class Shape:
    """What a rule can read in a report type: every path with an example (for the prompt), the
    paths that lead somewhere (for the check), and the item keys of each list."""

    examples: dict[str, str] = field(default_factory=dict)
    nodes: set[str] = field(default_factory=set)
    lists: dict[str, set[str]] = field(default_factory=dict)

    def prompt(self) -> str:
        lines = []
        for path, example in self.examples.items():
            lines.append(f"{path}: {example}")
            if keys := sorted(self.lists.get(path, ())):
                lines.extend(f"  @.{key}" for key in keys)
        return "\n".join(lines)

    def known(self, path: str) -> bool:
        """A `$.` path, with list indexes, that exists in the report."""
        tokens, current = path[2:].split("."), "$"
        for i, token in enumerate(tokens):
            if current in self.lists:
                if not token.isdigit():
                    return False
                rest = tokens[i + 1 :]
                return not rest or (len(rest) == 1 and rest[0] in self.lists[current])
            current = f"{current}.{token}"
            if current not in self.nodes:
                return False
        return True

    def items_of(self, path: Any) -> set[str] | None:
        return self.lists.get(path) if isinstance(path, str) else None


def paths_for(reports: list[Report], requires: list[str] | tuple[str, ...] = ()) -> Shape:
    """The shape of these reports, plus any attachment the rule requires that no sample has."""
    shape = Shape()

    def walk(path: str, value: Any, describe: bool = True) -> None:
        shape.nodes.add(path)
        if isinstance(value, dict):
            for key, inner in value.items():
                walk(f"{path}.{key}", inner, describe)
        elif isinstance(value, list):
            keys = shape.lists.setdefault(path, set())
            keys.update(k for item in value if isinstance(item, dict) for k in item)
            if describe:
                kind = "items; inside any/all use:" if keys else "values"
                shape.examples.setdefault(path, f"a list of {len(value)} {kind}")
        elif describe:
            shape.examples.setdefault(path, json.dumps(value)[:60])

    for report in reports:
        data = report.data()
        walk("$.type", data["type"])
        walk("$.fields", data["fields"])
        shape.nodes.update({"$.sections", "$.attachments", "$.text"})
        shape.examples.setdefault(
            "$.text", '"every section\'s text, in order" (ask it with passages: true to read a paragraph at a time)'
        )
        for section_id, body in data["sections"].items():
            shape.nodes.add(f"$.sections.{section_id}")
            shape.examples.setdefault(f"$.sections.{section_id}", json.dumps(body[:50] + "…"))
        for name in data["attachments"]:
            shape.nodes.add(f"$.attachments.{name}")
            shape.examples.setdefault(f"$.attachments.{name}", "attachment text")
        walk("$.tags", data["tags"])
        shape.examples["$.tags"] = json.dumps(report.tags)
    shape.nodes.add("$.attachments")
    for name in requires:
        if name not in ("report", "photos") and f"$.attachments.{name}" not in shape.nodes:
            shape.nodes.add(f"$.attachments.{name}")
            shape.examples[f"$.attachments.{name}"] = "attachment text (no sample has it)"
    shape.nodes.add("$.photos")
    shape.lists.setdefault("$.photos", set()).update({"caption", "date_stamp"})
    shape.examples.setdefault("$.photos", 'a list of photos; inside any/all use (date_stamp is "YYYY-MM-DD" or null):')
    return shape


def unknown_paths(node: Any, shape: Shape, items: set[str] | None = None) -> list[str]:
    """Paths in an expression that don't exist: `$.` paths against the report, `@.` paths and the
    field of min/max/sum against the item keys of the list they iterate."""
    if isinstance(node, str):
        if node.startswith("$."):
            return [] if shape.known(node) else [node]
        if node.startswith("@."):
            return [] if items is not None and node[2:] in items else [node]
        return []
    if isinstance(node, list):
        return [p for v in node for p in unknown_paths(v, shape, items)]
    if not isinstance(node, dict):
        return []
    found = []
    for op, args in node.items():
        if op in ("any", "all") and isinstance(args, list) and len(args) == 2:
            found += unknown_paths(args[0], shape, items)
            found += unknown_paths(args[1], shape, shape.items_of(args[0]))
        elif op == "ask" and isinstance(args, dict):
            found += unknown_paths(args.get("text"), shape, items)  # question, statement, phrases are text
        elif op in ("contains_any", "regex") and isinstance(args, list) and args:
            found += unknown_paths(args[0], shape, items)  # the phrases or pattern are text
        elif op in ("min", "max", "sum") and isinstance(args, list) and len(args) == 2:
            found += unknown_paths(args[0], shape, items)
            keys = shape.items_of(args[0])
            if keys is not None and isinstance(args[1], str) and args[1] not in keys:
                found.append(f"{args[0]} has no field {args[1]}")
        else:
            found += unknown_paths(args, shape, items)
    return found


def patterns_in(node: Any) -> list[str]:
    if isinstance(node, dict):
        mine = [node["regex"][1]] if isinstance(node.get("regex"), list) and len(node["regex"]) == 2 else []
        return mine + [p for v in node.values() for p in patterns_in(v)]
    if isinstance(node, list):
        return [p for v in node for p in patterns_in(v)]
    return []


def check(answer: CompilerAnswer, shape: Shape) -> Any:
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
    unknown = unknown_paths(when, shape)
    if unknown:
        raise CompileError(f"these paths don't exist in the report: {', '.join(unknown)}")
    for pattern in patterns_in(when):
        try:
            re.compile(pattern)
        except (re.error, TypeError) as error:
            raise CompileError(f"the regex {pattern!r} doesn't compile: {error}") from error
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
        f'<example>\n<rule title="{escape(r.title)}">\n{escape(r.body, quote=False)}\n</rule>\n'
        f'<answer bucket="{r.bucket}">\n'
        f"{json.dumps(r.when)}\nwording: {r.wording}\n</answer>\n</example>"
        for r in picked[:limit]
    )


def compile_rule(draft: Rule, judge: ModelJudge, reports: list[Report], bundled: list[Rule], text_classifier=None):
    if judge.name == "offline" or not hasattr(judge, "structured"):
        raise JudgeUnavailable(
            "The rule compiler needs a model. Set PREQA_MODEL to ollama:<model>, gemini:<model> or a Claude model."
        )
    for_type = [r for r in reports if r.type in draft.applies_to]
    if not for_type:
        raise CompileError(f"there's no sample report of type {', '.join(draft.applies_to)} to take field paths from")
    shape = paths_for(for_type, draft.requires)
    same_type = [r for r in bundled if set(r.applies_to) & set(draft.applies_to)] or bundled
    blocks = [
        f'<paths report_type="{escape(", ".join(draft.applies_to))}">\n{shape.prompt()}\n</paths>\n\n'
        f"{examples(same_type)}",
        f'Compile this rule.\n<rule title="{escape(draft.title)}">\n{escape(draft.body.strip(), quote=False)}\n</rule>',
    ]
    usage, attempts, error, answered_by = Usage(), 0, None, judge.name
    while attempts < 2:
        attempts += 1
        result = judge.structured(SYSTEM_PROMPT, blocks, CompilerAnswer)
        usage.add(result.usage)
        if result.fallback:
            answered_by = result.model
        answer = result.parsed
        if not isinstance(answer, CompilerAnswer):
            error = CompileError("the model's answer didn't fit the schema")
        else:
            try:
                when = check(answer, shape)
                break
            except CompileError as caught:
                error = caught
        rejected = answer.when_json if isinstance(answer, CompilerAnswer) else "(no answer)"
        rejected = f"<rejected>{escape(rejected, quote=False)}</rejected>"
        blocks = [*blocks[:2], f"Your answer was rejected: {error}.\n{rejected}\nAnswer again, fixing that."]
    else:
        raise error or CompileError("the model gave no answer")

    bucket = Bucket(answer.bucket)
    trials = []
    if bucket != Bucket.LLM:
        rule = draft.model_copy(update={"bucket": bucket, "when": when, "wording": answer.wording or draft.wording,
                                        "value_check": None, "offline": None, "disabled": False})  # fmt: skip
        for report in for_type:
            if not rule.applies(report.type, report.tags, report.client):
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
        compiled_from=draft.model_copy(update={"body": draft.body.strip()}).prose_hash,
        trials=trials,
        model=answered_by,
        input_tokens=usage.input_tokens + usage.cache_read_tokens,
        output_tokens=usage.output_tokens,
        attempts=attempts,
    )
