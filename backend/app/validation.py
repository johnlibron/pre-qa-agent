"""Report validation: the shape a report must have before it is analysed.

Each report type may have a schema file, ``<SCHEMAS_DIR>/<type>.yaml``, listing its fields with the
kind of value each holds, and the sections it must have. A report that breaks its schema can't be
analysed (Analyse is disabled, and the API refuses with 409) unless a reviewer overrides it with a
reason, which is recorded with the run. This is about shape, not content: a missing investigator is
a rule's finding when the schema allows ``null``, but a ``total_claimed`` of ``"lots"`` is a
validation problem.

A field is ``{type, nullable, optional, min, one_of, min_items, items, fields}``: ``type`` is one of
string, number, integer, boolean, date (YYYY-MM-DD), list or object. Every field is required unless
``optional``; ``null`` is allowed only when ``nullable``. ``items`` describes each object in a list,
``fields`` an object's own fields. A report type with no schema file is never refused.
"""

from __future__ import annotations

import math
import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.reports import Report

DEFAULT_SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt key is a mistake, not a default

    type: Literal["string", "number", "integer", "boolean", "date", "list", "object"]
    nullable: bool = False
    optional: bool = False
    min: float | None = None
    one_of: list[Any] | None = None
    min_items: int | None = None
    items: dict[str, FieldSpec] | None = None
    fields: dict[str, FieldSpec] | None = None


class ReportSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    fields: dict[str, FieldSpec] = {}
    sections: list[str] = []


class Problem(BaseModel):
    path: str = Field(description="Where in the report, for example fields.lines[2].amount or sections.summary.")
    message: str


class SchemaError(RuntimeError):
    pass


def load_schemas(directory: Path = DEFAULT_SCHEMAS_DIR) -> dict[str, ReportSchema]:
    """Every schema file, by report type. A malformed file stops start-up, naming the file."""
    schemas = {}
    for path in sorted(directory.glob("*.yaml")) if directory.is_dir() else []:
        try:
            schema = ReportSchema(**(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))
        except (ValueError, yaml.YAMLError) as error:
            raise SchemaError(f"{path}: {error}") from error
        if schema.type in schemas:
            raise SchemaError(f"{path}: a second schema for {schema.type}")
        schemas[schema.type] = schema
    return schemas


def _kind_ok(spec: FieldSpec, value: Any) -> bool:
    match spec.type:
        case "string":
            return isinstance(value, str) and value.strip() != ""
        case "number":
            return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
        case "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        case "boolean":
            return isinstance(value, bool)
        case "date":
            if not isinstance(value, str) or not DATE.match(value):
                return False
            try:
                date.fromisoformat(value)
            except ValueError:
                return False
            return True
        case "list":
            return isinstance(value, list)
        case "object":
            return isinstance(value, dict)
    return False


KIND = {
    "string": "text",
    "number": "a number",
    "integer": "a whole number",
    "boolean": "true or false",
    "date": "a date (YYYY-MM-DD)",
    "list": "a list",
    "object": "an object",
}


def _check_fields(specs: dict[str, FieldSpec], data: Any, prefix: str, out: list[Problem]) -> None:
    if not isinstance(data, dict):
        out.append(Problem(path=prefix, message="must be an object"))
        return
    for name, spec in specs.items():
        path = f"{prefix}.{name}"
        if name not in data:
            if not spec.optional:
                out.append(Problem(path=path, message="is missing"))
            continue
        _check_value(spec, data[name], path, out)


def _check_value(spec: FieldSpec, value: Any, path: str, out: list[Problem]) -> None:
    if value is None:
        if not spec.nullable:
            out.append(Problem(path=path, message="is empty"))
        return
    if not _kind_ok(spec, value):
        empty = spec.type == "string" and isinstance(value, str)
        out.append(Problem(path=path, message="is empty" if empty else f"must be {KIND[spec.type]}"))
        return
    if spec.min is not None and spec.type in ("number", "integer") and value < spec.min:
        out.append(Problem(path=path, message=f"must be at least {spec.min:g}"))
    if spec.one_of is not None and value not in spec.one_of:
        out.append(Problem(path=path, message=f"must be one of {', '.join(map(str, spec.one_of))}"))
    if spec.type == "list":
        if spec.min_items is not None and len(value) < spec.min_items:
            out.append(Problem(path=path, message=f"needs at least {spec.min_items}"))
        for i, item in enumerate(value):
            if spec.items is not None:
                _check_fields(spec.items, item, f"{path}[{i}]", out)
    if spec.type == "object" and spec.fields is not None:
        _check_fields(spec.fields, value, path, out)


def validate(report: Report, schema: ReportSchema | None) -> list[Problem]:
    """Every way the report breaks its schema; empty when it has none or keeps to it."""
    if schema is None:
        return []
    out: list[Problem] = []
    _check_fields(schema.fields, report.fields, "fields", out)
    bodies = {s.id: s.body for s in report.sections}
    for section in schema.sections:
        if section not in bodies:
            out.append(Problem(path=f"sections.{section}", message="is missing"))
        elif not bodies[section].strip():
            out.append(Problem(path=f"sections.{section}", message="is empty"))
    return out
