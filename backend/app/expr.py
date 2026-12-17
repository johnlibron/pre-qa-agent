"""A small expression language for rules that code can decide.

An expression is JSON. A string starting with ``$.`` is a path into the job record, ``@.`` a path
into the current item of an ``any``/``all`` loop, and ``@`` the item itself. Anything else is a
literal. ``regex`` returns the first capture group (or the whole match), or null. Operators are one-key objects:

    {"and": [e, ...]}  {"or": [e, ...]}  {"not": e}
    {"present": path}  {"absent": path}
    {"eq": [a, b]}  {"ne": [a, b]}  {"gt": [a, b]}  {"gte": [a, b]}  {"lt": [a, b]}  {"lte": [a, b]}
    {"in": [a, [x, y]]}
    {"add": [a, b]}  {"sub": [a, b]}  {"mul": [a, b]}  {"abs": a}
    {"len": path}  {"min": [list_path, field]}  {"max": [list_path, field]}  {"sum": [list_path, field]}
    {"contains_any": [text, ["phrase", ...]]}  {"regex": [text, "pattern"]}
    {"days_between": [date_a, date_b]}
    {"any": [list_path, e]}  {"all": [list_path, e]}
    {"ask": {"text": path, "question": "...", "statement": "...", "phrases": [...], "passages": true}}

``ask`` hands a yes/no question about free text to the text classifier and is true when the
classifier's answer is "yes" with probability of at least 0.5. The machine-learning classifier
tests whether the text entails ``statement``; the phrase matcher uses ``phrases``. With
``passages: true`` the text is read a paragraph at a time and the best paragraph answers: for a
question whose answer is one sentence anywhere in a long text, such as ``$.text``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Any

Asker = Callable[[str, dict], float]

OPERATORS = {
    "and", "or", "not", "present", "absent", "eq", "ne", "gt", "gte", "lt", "lte", "in",
    "add", "sub", "mul", "abs", "len", "min", "max", "sum", "days_between", "any", "all", "ask",
    "contains_any", "regex",
}  # fmt: skip


class ExpressionError(ValueError):
    pass


_MISSING = object()


def resolve(path: str, job: Any, item: Any = None) -> Any:
    if path == "@":
        return item
    root, rest = (job, path[2:]) if path.startswith("$.") else (item, path[2:])
    value = root
    for part in rest.split("."):
        if isinstance(value, dict):
            value = value.get(part, _MISSING)
        elif isinstance(value, list) and part.isdigit():
            index = int(part)
            value = value[index] if index < len(value) else _MISSING
        else:
            value = _MISSING
        if value is _MISSING:
            return None
    return value


def _is_path(value: Any) -> bool:
    return isinstance(value, str) and (value == "@" or value.startswith(("$.", "@.")))


def _is_present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str | list | dict):
        return len(value) > 0
    return True


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def validate(expr: Any) -> None:
    """Raise ExpressionError if the expression uses an unknown operator or a malformed argument."""
    if isinstance(expr, dict):
        if len(expr) != 1:
            raise ExpressionError(f"an operator object must have exactly one key, got {sorted(expr)}")
        (op, arg), = expr.items()  # fmt: skip
        if op not in OPERATORS:
            raise ExpressionError(f"unknown operator {op!r}")
        if op == "ask":
            if not isinstance(arg, dict) or not {"text", "question", "phrases"} <= arg.keys():
                raise ExpressionError("ask needs text, question and phrases (and ideally a statement)")
            unknown = arg.keys() - {"text", "question", "phrases", "statement", "passages"}
            if unknown:
                raise ExpressionError(f"ask doesn't take {sorted(unknown)}")
            return
        for child in arg if isinstance(arg, list) else [arg]:
            validate(child)
    elif isinstance(expr, list):
        for child in expr:
            validate(child)


def asks(expr: Any) -> list[dict]:
    """Every ``ask`` node in the expression, in order."""
    if isinstance(expr, dict):
        (op, arg), = expr.items()  # fmt: skip
        if op == "ask":
            return [arg]
        return [a for child in (arg if isinstance(arg, list) else [arg]) for a in asks(child)]
    if isinstance(expr, list):
        return [a for child in expr for a in asks(child)]
    return []


def evaluate(expr: Any, job: Any, asker: Asker | None = None, item: Any = None) -> Any:
    def ev(e: Any, it: Any = item) -> Any:
        return evaluate(e, job, asker, it)

    if _is_path(expr):
        return resolve(expr, job, item)
    if not isinstance(expr, dict):
        return expr

    (op, arg), = expr.items()  # fmt: skip
    match op:
        case "and":
            return all(ev(e) for e in arg)
        case "or":
            return any(ev(e) for e in arg)
        case "not":
            return not ev(arg)
        case "present":
            return _is_present(ev(arg))
        case "absent":
            return not _is_present(ev(arg))
        case "eq" | "ne" | "gt" | "gte" | "lt" | "lte":
            left, right = ev(arg[0]), ev(arg[1])
            if op == "eq":
                return left == right
            if op == "ne":
                return left != right
            if left is None or right is None:
                return False
            return {
                "gt": left > right,
                "gte": left >= right,
                "lt": left < right,
                "lte": left <= right,
            }[op]
        case "in":
            return ev(arg[0]) in [ev(x) for x in arg[1]]
        case "add" | "sub" | "mul":
            left, right = ev(arg[0]) or 0, ev(arg[1]) or 0
            return {"add": left + right, "sub": left - right, "mul": left * right}[op]
        case "abs":
            return abs(ev(arg) or 0)
        case "len":
            value = ev(arg)
            return len(value) if isinstance(value, list | dict | str) else 0
        case "min" | "max" | "sum":
            values = [x.get(arg[1]) for x in ev(arg[0]) or [] if isinstance(x, dict)]
            values = [v for v in values if v is not None]
            if op == "sum":
                return sum(values)
            if not values:
                return None
            return min(values) if op == "min" else max(values)
        case "contains_any":
            text = str(ev(arg[0]) or "").lower()
            return any(str(phrase).lower() in text for phrase in arg[1])
        case "regex":
            found = re.search(arg[1], str(ev(arg[0]) or ""), re.IGNORECASE)
            if not found:
                return None
            return found.group(1) if found.groups() else found.group(0)
        case "days_between":
            first, second = ev(arg[0]), ev(arg[1])
            if not first or not second:
                return None
            return abs((_as_date(second) - _as_date(first)).days)
        case "any" | "all":
            items = ev(arg[0]) or []
            test = any if op == "any" else all
            return test(ev(arg[1], it) for it in items)
        case "ask":
            if asker is None:
                raise ExpressionError("this rule asks the text classifier, but no classifier was given")
            text = ev(arg["text"]) or ""
            return asker(str(text), arg) >= 0.5
    raise ExpressionError(f"unknown operator {op!r}")
