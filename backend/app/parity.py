"""What the code checks answer, for the browser's copy of them to match.

The web app runs the code checks itself when the API can't be reached (`frontend/src/lib/offline.ts`).
This writes the cases its tests compare against: every sample report with the findings the server's
quick checks give, and one case per operator edge. The text rules are answered by the phrase
matcher, the classifier the browser has. Regenerate after changing the expression language or the bundled rules:

    python -m app.parity > ../frontend/src/test/offline-parity.json
"""

from __future__ import annotations

import json
from typing import Any

from app import classifier, engine, expr
from app.engine import _clip
from app.reports import Report, load_samples
from app.rules import Bucket, load_rules

# One case per operator and edge: (expression, record, item). Each answers a value or "error".
EXPRESSIONS: list[tuple[Any, Any, Any]] = [
    ({"and": [True, {"eq": ["$.a", 1]}]}, {"a": 1}, None),
    ({"or": [False, {"ne": ["$.a", 1]}]}, {"a": 1.0}, None),
    ({"not": {"present": "$.a"}}, {"a": ""}, None),
    ({"present": "$.a.0.b"}, {"a": [{"b": 0}]}, None),
    ({"absent": "$.a"}, {"a": []}, None),
    ({"absent": "$.a"}, {"a": {}}, None),
    ({"eq": ["$.a", "$.b"]}, {"a": [1, {"x": True}], "b": [1.0, {"x": 1}]}, None),
    ({"eq": ["$.a", "$.b"]}, {"a": "1", "b": 1}, None),
    ({"gt": ["$.a", 3]}, {"a": 3.5}, None),
    ({"gt": ["$.a", 3]}, {"a": None}, None),
    ({"gte": ["$.a", "$.b"]}, {"a": "2026-01-02", "b": "2026-01-02"}, None),
    ({"lt": ["$.a", 3]}, {"a": "2"}, None),
    ({"lte": ["$.a", True]}, {"a": 1}, None),
    ({"in": ["$.a", ["x", "$.b"]]}, {"a": "y", "b": "y"}, None),
    ({"add": ["$.a", "$.b"]}, {"a": None, "b": 2}, None),
    ({"add": ["$.a", "$.b"]}, {"a": "x", "b": "y"}, None),
    ({"add": ["$.a", 1]}, {"a": "x"}, None),
    ({"sub": ["$.a", "$.b"]}, {"a": 10, "b": 2.5}, None),
    ({"mul": ["$.a", 3]}, {"a": 0.1}, None),
    ({"abs": {"sub": [1, 4]}}, {}, None),
    ({"abs": "$.a"}, {"a": "x"}, None),
    ({"len": "$.a"}, {"a": "héllo"}, None),
    ({"len": "$.a"}, {"a": 5}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 1}, {"n": 2.5}, {"m": 9}, 4]}, None),
    ({"sum": ["$.a", "n"]}, {"a": []}, None),
    ({"min": ["$.a", "n"]}, {"a": [{"n": 3}, {"n": 1}]}, None),
    ({"max": ["$.a", "n"]}, {"a": []}, None),
    ({"max": ["$.a", "n"]}, {"a": [{"n": 1}, {"n": "x"}]}, None),
    ({"contains_any": ["$.a", ["Partner", "spouse"]]}, {"a": "My PARTNER came"}, None),
    ({"contains_any": ["$.a", ["true"]]}, {"a": True}, None),
    ({"regex": ["$.a", "total (\\d+)"]}, {"a": "Total 120 USD"}, None),
    ({"regex": ["$.a", "total \\d+"]}, {"a": "Total 120 USD"}, None),
    ({"regex": ["$.a", "x(y)?z"]}, {"a": "xz"}, None),
    ({"regex": ["$.a", "nothing"]}, {"a": None}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-03-01", "b": "2026-02-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-03-01", "b": None}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-03-01", "b": "1 March"}, None),
    ({"any": ["$.a", {"gt": ["@.n", 1]}]}, {"a": [{"n": 1}, {"n": 2}]}, None),
    ({"all": ["$.a", {"gt": ["@.n", 1]}]}, {"a": [{"n": 1}, {"n": 2}]}, None),
    ({"all": ["$.a", {"gt": ["@.n", 1]}]}, {"a": []}, None),
    ({"any": ["$.a", {"eq": ["@", "k"]}]}, {"a": {"k": 1}}, None),
    ({"any": ["$.a", {"eq": ["@", "b"]}]}, {"a": "abc"}, None),
    ({"eq": ["@.x", 2]}, {}, {"x": 2}),
    ({"ask": {"text": "$.a", "question": "q", "phrases": ["p"]}}, {"a": "p"}, None),
    ({"regex": ["$.a", "end\\Z"]}, {"a": "the end"}, None),
    ({"regex": ["$.a", "\\Aabc"]}, {"a": "abc"}, None),
    ({"regex": ["$.a", "x$"]}, {"a": "x\n"}, None),
    ({"regex": ["$.a", "[$]"]}, {"a": "cost $5"}, None),
    ({"regex": ["$.a", "a{,2}"]}, {"a": "aa"}, None),
    ({"regex": ["$.a", "(\\s)"]}, {"a": "a\x1cb"}, None),
    ({"regex": ["$.a", "([^\\s]+)"]}, {"a": "\x1cab"}, None),
    ({"regex": ["$.a", "(?P<n>ab)"]}, {"a": "xab"}, None),
    ({"regex": ["$.a", "(?i)ABC"]}, {"a": "abc"}, None),
    ({"regex": ["$.a", "(?s)a.b"]}, {"a": "a\nb"}, None),
    ({"regex": ["$.a", "a.b"]}, {"a": "a\nb"}, None),
    ({"regex": ["$.a", "(\\w+)"]}, {"a": "total 12"}, None),
    ({"regex": ["$.a", "x(?=y)"]}, {"a": "xy"}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 10.0}, {"n": 10.37}, {"n": 10.37}]}, None),
    ({"eq": [{"sum": ["$.a", "n"]}, 1.0]}, {"a": [{"n": 0.1}] * 10}, None),
    ({"absent": "$.fields.constructor"}, {"fields": {}}, None),
    ({"present": "$.a.toString"}, {"a": {}}, None),
    ({"sum": ["$.a", "valueOf"]}, {"a": [{}, {}]}, None),
    ({"contains_any": ["$.a", ["['x', None, True]"]]}, {"a": ["x", None, True]}, None),
    ({"regex": ["$.a", "('b': 1.5)"]}, {"a": {"b": 1.5}}, None),
    ({"contains_any": ["$.a", ["1e-05"]]}, {"a": 0.00001}, None),
    ({"contains_any": ["$.a", ["10.5"]]}, {"a": 10.5}, None),
    ({"contains_any": ["$.a", ['"it\'s"']]}, {"a": ["it's"]}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "202603-01", "b": "2026-03-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "20260301", "b": "2026-03-31"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "0099-01-01", "b": "0099-01-31"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-W10-1", "b": "2026-03-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026W107", "b": "2026-03-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-02-30", "b": "2026-03-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-W10", "b": "2026-03-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-W53-1", "b": "2026-12-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2025-W53-1", "b": "2025-12-01"}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-W10-8", "b": "2026-03-01"}, None),
    ({"gt": ["$.a", "$.b"]}, {"a": "\U0001f600", "b": "\uffff"}, None),
    ({"len": "$.a"}, {"a": "a\U0001f600"}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 3}, {"n": 0.1}, {"n": 0.2}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 3.0}, {"n": 0.1}, {"n": 0.2}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 10}, {"n": 10.37}, {"n": 10.37}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 0.1}, {"n": 0.2}, {"n": 3}, {"n": 0.3}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": True}, {"n": 0.1}, {"n": 0.7}]}, None),
    ({"regex": ["$.a", "(ſ)"]}, {"a": "s"}, None),
    ({"regex": ["$.a", "(s)"]}, {"a": "ſ"}, None),
    ({"regex": ["$.a", "(\u212a)"]}, {"a": "k"}, None),
    ({"regex": ["$.a", "(ß)"]}, {"a": "\u1e9e"}, None),
    ({"regex": ["$.a", "([a-z])"]}, {"a": "ſ"}, None),
    ({"regex": ["$.a", "([^a-z])"]}, {"a": "ſ"}, None),
    ({"regex": ["$.a", "(σ)"]}, {"a": "ς"}, None),
    ({"regex": ["$.a", "a\\-b"]}, {"a": "a-b"}, None),
    ({"regex": ["$.a", "[a\\-c]+"]}, {"a": "x-a"}, None),
    ({"regex": ["$.a", "\\#(\\d+)"]}, {"a": "no #42"}, None),
    ({"regex": ["$.a", "x{"]}, {"a": "x{"}, None),
    ({"regex": ["$.a", "a{,}c"]}, {"a": "aaac"}, None),
    ({"regex": ["$.a", "a{}"]}, {"a": "a{}"}, None),
    ({"regex": ["$.a", "a]"]}, {"a": "a]"}, None),
    ({"regex": ["$.a", "a{2,3}"]}, {"a": "aaaa"}, None),
    ({"regex": ["$.a", "(?<=a)b"]}, {"a": "ab"}, None),
    ({"contains_any": ["$.a", ["['a\\xa0b']"]]}, {"a": ["a\xa0b"]}, None),
    ({"regex": ["$.a", "(.*)"]}, {"a": [1.5e300]}, None),
    ({"regex": [{"mul": ["$.a", "$.a"]}, "(.*)"]}, {"a": 1e200}, None),
    ({"days_between": ["$.a", "$.b"]}, {"a": "2026-01-01", "b": "9999-W52-7"}, None),
    ({"contains_any": ["$.l", ["[-0.0, 2.0]"]]}, {"l": [-0.0, 2.0]}, None),
    ({"regex": ["$.a", "(\\u0041)"]}, {"a": "A"}, None),
    ({"regex": ["$.a", "(\\x41)"]}, {"a": "A"}, None),
    ({"regex": ["$.a", "a{2}"]}, {"a": "aa"}, None),
]

# Cases where the browser refuses (the check can't run there) rather than risk a different answer.
REFUSED: list[tuple[Any, Any, Any]] = [
    ({"regex": ["$.a", "(\\w+)"]}, {"a": "café"}, None),
    ({"regex": ["$.a", "(\\d+)"]}, {"a": "٣٤"}, None),
    ({"regex": ["$.a", "\\bcafé\\b"]}, {"a": "cafés"}, None),
    ({"regex": ["$.a", "(.)"]}, {"a": "\U0001f600"}, None),
    ({"regex": ["$.a", "(?x)a b"]}, {"a": "ab"}, None),
    ({"regex": ["$.a", "a++b"]}, {"a": "aab"}, None),
    ({"regex": ["$.a", "(?i:a)b"]}, {"a": "Ab"}, None),
    ({"contains_any": ["$.a", ["10"]]}, {"a": 10}, None),
    ({"sum": [[{"n": 3}, {"n": 0.1}, {"n": 0.2}], "n"]}, {}, None),  # whole numbers written in the rule itself
    ({"regex": ["$.a", "(ı)"]}, {"a": "I"}, None),
    ({"regex": ["$.a", "(i)"]}, {"a": "İ"}, None),
    ({"regex": ["$.a", "\\N{LATIN SMALL LETTER E WITH ACUTE}"]}, {"a": "é"}, None),
    ({"regex": ["$.a", "\\U000000e9"]}, {"a": "é"}, None),
    ({"regex": ["$.a", "\\a"]}, {"a": "a"}, None),
    ({"regex": ["$.a", "(c)(a)?b\\2"]}, {"a": "cb"}, None),
    ({"regex": ["$.a", "(?P<n>c)(?P<m>a)?b(?P=m)"]}, {"a": "cb"}, None),
    ({"regex": ["$.a", "(?<=a+)b"]}, {"a": "aab"}, None),
    ({"regex": ["$.a", "'(\\w)'"]}, {"a": {"b": "x", "1": "y"}}, None),
    ({"eq": ["$.a.١", 2]}, {"a": [1, 2]}, None),
    ({"ask": {"text": "$.a", "question": "q", "phrases": [1.5]}}, {"a": "1.5"}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 2**53}, {"n": 1}, {"n": -1}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 0.1}, {"n": 10**16}, {"n": -(10**16)}]}, None),
    ({"sum": ["$.a", "n"]}, {"a": [{"n": 10**19}, {"n": -(10**19)}, {"n": 0.1}]}, None),
    ({"contains_any": ["$.a", ["9007199254740993"]]}, {"a": [9007199254740993]}, None),
    ({"regex": ["$.a", "\\cA"]}, {"a": "\x01"}, None),
    ({"regex": ["$.a", "[\\p{L}]"]}, {"a": "a"}, None),
    ({"regex": ["$.a", "\\u{41}"]}, {"a": "A"}, None),
    ({"regex": ["$.a", "[\\x00-\\s]"]}, {"a": "a"}, None),
    ({"regex": ["$.a", "[\\s-z]"]}, {"a": "a"}, None),
    ({"regex": ["$.a", "a{4294967295}"]}, {"a": "a"}, None),
]

# Texts the classifier splits into passages, and clips for a finding.
TEXTS = [
    ("one\n\n  two  \nthree", 1200),
    ("First sentence here. Second one! Third? Fourth.", 20),
    ("\U0001f600" * 12 + ". " + "b" * 15, 10),
    ("a\x1cb", 1200),
    ("x" * 30, 12),
]


def _answer(expression: Any, record: Any, item: Any) -> Any:
    try:
        return expr.evaluate(expression, record, classifier.RecordingAsker(classifier.PhraseClassifier()), item)
    except (TypeError, ValueError):
        return "error"


def _case(report) -> dict:
    rules = [r for r in load_rules() if r.bucket != Bucket.LLM]
    runnable, not_run = engine.select(rules, report)
    findings = engine.quick_checks(report, runnable, classifier.PhraseClassifier()) + not_run
    return {
        "report_id": report.id,
        "record": report.data(),
        "whole_floats": Report.whole_floats(report.data()),
        "inputs": sorted(report.available_inputs()),
        "pages": {section.id: n for n, section in enumerate(report.sections, start=1)},
        "findings": [
            {
                "rule_id": f.rule_id,
                "status": f.status,
                "page": f.page,
                "evidence": f.evidence,
                "decided_by": f.decided_by,
                "classifier": [
                    {"probability": a.probability, "matched": a.matched, "passage": a.passage} for a in f.classifier
                ],
            }
            for f in sorted(findings, key=lambda f: f.rule_id)
        ],
    }


def build() -> dict:
    return {
        "expressions": [
            {
                "expression": e,
                "record": r,
                "item": i,
                "whole_floats": Report.whole_floats(r),
                "item_whole_floats": Report.whole_floats(i),
                "answer": _answer(e, r, i),
            }
            for e, r, i in EXPRESSIONS
        ],
        "rules": [
            r.model_dump(
                mode="json",
                include={
                    "id",
                    "title",
                    "bucket",
                    "severity",
                    "pack",
                    "section",
                    "applies_to",
                    "tags",
                    "clients",
                    "requires",
                    "disabled",
                    "wording",
                    "when",
                },
            )
            for r in load_rules()
            if r.bucket != Bucket.LLM
        ],  # fmt: skip
        "refused": [
            {"expression": e, "record": r, "item": i, "whole_floats": Report.whole_floats(r)} for e, r, i in REFUSED
        ],
        "passages": [
            {"text": t, "limit": n, "pieces": classifier.passages(t, n), "clip": _clip(t, n)} for t, n in TEXTS
        ],
        "reports": [_case(report) for report in load_samples().values()],
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=1, sort_keys=True))
