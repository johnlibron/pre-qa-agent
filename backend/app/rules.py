"""Rule files: one Markdown file per check, frontmatter for code, body for people and the model.

The frontmatter decides *whether* a rule applies (report type, tags, attachments it needs) and, for
code and text rules, the expression that decides it. The body is the check in the compliance
team's own words: the model reads it for LLM rules, and people read it for all of them.

Rules live in packs, one folder per report type family, under ``RULES_DIR`` (``app/rules`` by
default). Point ``RULES_DIR`` at your own folder to check your own reports. Rules written in the web
app are saved as the same kind of file under ``CUSTOM_RULES_DIR`` and loaded after the bundled ones.
"""

from __future__ import annotations

import hashlib
import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator, model_validator

from app import expr
from app.reports import CLIENT_PATTERN

# A rule's clients take the same form as a report's client, or the rule could never apply.
ClientId = Annotated[str, StringConstraints(pattern=CLIENT_PATTERN)]
Clients = Annotated[list[ClientId], Field(min_length=1)]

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
    clients: Clients | None = Field(None, description="Only reports for these clients; every client when left out.")
    requires: list[str] = Field(default_factory=list)
    when: Any = None
    wording: str
    value_check: ValueCheck | None = None
    offline: Offline | None = None
    disabled: bool = False
    compiled_from: str | None = Field(None, description="Hash of the body the `when` was compiled from.")
    pack: str = ""
    body: str = ""
    file: str = ""
    source: Literal["bundled", "custom"] = "bundled"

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

    @property
    def stale(self) -> bool:
        """The body changed after the expression was compiled from it."""
        return self.compiled_from is not None and self.compiled_from != self.prose_hash

    def applies(self, report_type: str, tags: list[str], client: str | None = None) -> bool:
        if self.disabled or report_type not in self.applies_to:
            return False
        if self.clients is not None and client not in self.clients:
            return False
        return self.tags is None or bool(set(self.tags) & set(tags))


class RuleFileError(RuntimeError):
    pass


FRONTMATTER_ORDER = [
    "id", "title", "bucket", "severity", "section", "applies_to", "tags", "clients", "requires", "disabled",
    "when", "compiled_from", "value_check", "offline", "wording",
]  # fmt: skip


def to_markdown(rule: Rule) -> str:
    """The rule as a rule file: frontmatter for code, then the body. ``parse_rule_file`` reads it back."""
    data = rule.model_dump(mode="json", exclude_none=True)
    front = {key: data[key] for key in FRONTMATTER_ORDER if key in data}
    if not front.get("requires"):
        front.pop("requires", None)
    if not front.get("disabled"):
        front.pop("disabled", None)
    if front.get("offline") == {"values": {}}:
        front.pop("offline")
    yaml_text = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=100)
    return f"---\n{yaml_text}---\n{rule.body.strip()}\n"


def file_name(rule: Rule) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", rule.title.lower()).strip("-")[:48].rstrip("-")
    return f"{rule.id}-{slug or 'rule'}.md"


def parse_rule_file(path: Path, pack: str = "", source: str = "bundled") -> Rule:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise RuleFileError(f"{path}: must start with a --- frontmatter block")
    try:
        _, front, body = text.split("---\n", 2)
        data = yaml.safe_load(front) or {}
        return Rule(**data, pack=pack, body=body.strip(), file=path.name, source=source)
    except (ValueError, yaml.YAMLError, ValidationError) as error:
        raise RuleFileError(f"{path}: {error}") from error


def _read_dir(directory: Path, source: str) -> list[Rule]:
    if not directory.is_dir():
        return []
    return [
        parse_rule_file(path, pack=path.parent.name if path.parent != directory else "", source=source)
        for path in sorted(directory.rglob("*.md"))
        if path.name.upper() != "README.MD"
    ]


def load_rules(directory: Path = DEFAULT_RULES_DIR, custom_dir: Path | None = None) -> list[Rule]:
    """Load every rule file, bundled then custom. A malformed file stops loading, naming the file."""
    rules = _read_dir(directory, "bundled") + (_read_dir(custom_dir, "custom") if custom_dir else [])
    seen: set[str] = set()
    for rule in rules:
        if rule.id in seen:
            raise RuleFileError(f"{rule.file}: duplicate rule id {rule.id}")
        seen.add(rule.id)
    return rules
