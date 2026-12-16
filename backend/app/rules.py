"""Rule files: one Markdown file per check, frontmatter for code, body for people and the model.

The frontmatter decides *whether* a rule applies (report type, tags, attachments it needs) and, for
code and text rules, the expression that decides it. The body is the check in the compliance
team's own words: the model reads it for LLM rules, and people read it for all of them.

Rules live in packs, one folder per report type family, under ``RULES_DIR`` (``app/rules`` by
default). Point ``RULES_DIR`` at your own folder to check your own reports.
"""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app import expr

DEFAULT_RULES_DIR = Path(__file__).resolve().parent / "rules"


class Bucket(StrEnum):
    CODE = "code"
    TEXT = "text"
    LLM = "llm"


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"


class ValueCheck(BaseModel):
    """A code check that settles an LLM rule from the figure the model read off the report."""

    label: str
    path: str
    tolerance: float = 0


class Offline(BaseModel):
    """How the keyless offline judge approximates an LLM rule. Not used when a model is configured."""

    flag_when: Any = None
    evidence: Any = None
    values: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _valid_expressions(self) -> Offline:
        for value in [self.flag_when, self.evidence, *self.values.values()]:
            if value is not None:
                expr.validate(value)
        return self


class Rule(BaseModel):
    id: str = Field(pattern=r"^[A-Z]{2,6}-\d{3}$")
    title: str
    bucket: Bucket
    severity: Severity
    section: str | None = None
    applies_to: list[str]
    tags: list[str] | None = None
    requires: list[str] = Field(default_factory=list)
    when: Any = None
    wording: str
    value_check: ValueCheck | None = None
    offline: Offline | None = None
    disabled: bool = False
    pack: str = ""
    body: str = ""
    file: str = ""

    @field_validator("when")
    @classmethod
    def _valid_expression(cls, value: Any) -> Any:
        if value is not None:
            expr.validate(value)
        return value

    @model_validator(mode="after")
    def _bucket_matches(self) -> Rule:
        if self.bucket in (Bucket.CODE, Bucket.TEXT) and self.when is None:
            raise ValueError(f"a {self.bucket} rule needs a `when` expression")
        if self.bucket == Bucket.LLM and self.when is not None:
            raise ValueError("an llm rule is judged by the model and must not have `when`")
        if self.bucket != Bucket.LLM and (self.value_check or self.offline):
            raise ValueError("value_check and offline only apply to llm rules")
        if self.bucket == Bucket.TEXT and not expr.asks(self.when):
            raise ValueError("a text rule must ask the classifier at least once")
        if self.bucket == Bucket.CODE and expr.asks(self.when):
            raise ValueError("a code rule must not ask the classifier; make it a text rule")
        return self

    @property
    def prose_hash(self) -> str:
        return hashlib.sha256(self.body.encode()).hexdigest()[:12]

    def applies(self, report_type: str, tags: list[str]) -> bool:
        if self.disabled or report_type not in self.applies_to:
            return False
        return self.tags is None or bool(set(self.tags) & set(tags))


class RuleFileError(RuntimeError):
    pass


def parse_rule_file(path: Path, pack: str = "") -> Rule:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise RuleFileError(f"{path}: must start with a --- frontmatter block")
    try:
        _, front, body = text.split("---\n", 2)
        data = yaml.safe_load(front) or {}
        return Rule(**data, pack=pack, body=body.strip(), file=path.name)
    except (ValueError, yaml.YAMLError, ValidationError) as error:
        raise RuleFileError(f"{path}: {error}") from error


def load_rules(directory: Path = DEFAULT_RULES_DIR) -> list[Rule]:
    """Load every rule file. A malformed file stops the service from starting, naming the file."""
    rules = [
        parse_rule_file(path, pack=path.parent.name if path.parent != directory else "")
        for path in sorted(directory.rglob("*.md"))
        if path.name.upper() != "README.MD"
    ]
    seen: set[str] = set()
    for rule in rules:
        if rule.id in seen:
            raise RuleFileError(f"{rule.file}: duplicate rule id {rule.id}")
        seen.add(rule.id)
    return rules
