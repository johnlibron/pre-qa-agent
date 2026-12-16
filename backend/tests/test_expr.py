import pytest

from app import expr

JOB = {
    "fields": {
        "total": 100,
        "a": 60,
        "b": 40,
        "start": "2026-01-01",
        "end": "2026-01-31",
        "lines": [{"amount": 30, "note": "Taxi"}, {"amount": 70, "note": "Dinner and wine"}],
        "empty": [],
    },
    "sections": {"summary": "Met the client in Boston. Total was approximately $100."},
}


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ({"eq": [{"add": ["$.fields.a", "$.fields.b"]}, "$.fields.total"]}, True),
        ({"gt": [{"abs": {"sub": ["$.fields.a", "$.fields.total"]}}, 30]}, True),
        ({"present": "$.fields.empty"}, False),
        ({"absent": "$.fields.missing"}, True),
        ({"len": "$.fields.lines"}, 2),
        ({"sum": ["$.fields.lines", "amount"]}, 100),
        ({"max": ["$.fields.lines", "amount"]}, 70),
        ({"min": ["$.fields.empty", "amount"]}, None),
        ({"days_between": ["$.fields.start", "$.fields.end"]}, 30),
        ({"any": ["$.fields.lines", {"gt": ["@.amount", 50]}]}, True),
        ({"all": ["$.fields.lines", {"gt": ["@.amount", 50]}]}, False),
        ({"in": ["$.fields.total", [1, 100]]}, True),
        ({"contains_any": ["$.sections.summary", ["Client", "nothing"]]}, True),
        ({"regex": ["$.sections.summary", r"([^.]*approximately[^.]*\.)"]}, " Total was approximately $100."),
        ({"not": {"or": [False, {"lt": ["$.fields.missing", 3]}]}}, True),
        ("$.fields.lines.1.note", "Dinner and wine"),
    ],
)
def test_operators(expression, expected):
    assert expr.evaluate(expression, JOB) == expected


def test_ask_uses_the_classifier_per_item():
    calls = []

    def asker(text, question, phrases):
        calls.append(text)
        return 0.9 if "wine" in text else 0.1

    rule = {"any": ["$.fields.lines", {"ask": {"text": "@.note", "question": "Alcohol?", "phrases": ["wine"]}}]}
    assert expr.evaluate(rule, JOB, asker) is True
    assert calls == ["Taxi", "Dinner and wine"]


def test_ask_without_a_classifier_is_an_error():
    with pytest.raises(expr.ExpressionError):
        expr.evaluate({"ask": {"text": "$.x", "question": "?", "phrases": []}}, JOB)


@pytest.mark.parametrize(
    "bad",
    [{"nope": 1}, {"and": [{"eq": [1, 1]}, {"bogus": []}]}, {"eq": [1, 2], "ne": [1, 2]}, {"ask": {"text": "$.x"}}],
)
def test_validate_rejects_malformed_expressions(bad):
    with pytest.raises(expr.ExpressionError):
        expr.validate(bad)


def test_asks_lists_every_classifier_question():
    rule = {"and": [{"ask": {"text": "$.a", "question": "q1", "phrases": []}},
                    {"not": {"ask": {"text": "$.b", "question": "q2", "phrases": []}}}]}  # fmt: skip
    assert [a["question"] for a in expr.asks(rule)] == ["q1", "q2"]
