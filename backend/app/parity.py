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
from app.reports import load_samples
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
            {"expression": e, "record": r, "item": i, "answer": _answer(e, r, i)} for e, r, i in EXPRESSIONS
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
        "reports": [_case(report) for report in load_samples().values()],
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=1, sort_keys=True))
