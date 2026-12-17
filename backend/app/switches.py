"""Feature switches: turn a part of the app on or off without a deploy, for every report or only some.

There is no sign-in, so "who sees it" is "which reports": a switch is off, on for every report, or
on only for the report types it lists. A switch nobody has set yet takes its default from the
settings, so an install behaves as configured until someone changes it on the Switches page. Every
change records who made it and when.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field

from app.config import Settings


@dataclass(frozen=True)
class Definition:
    name: str
    title: str
    description: str
    default: bool


def definitions(settings: Settings) -> dict[str, Definition]:
    rows = [
        Definition("pre_qa", "Pre-QA panel", "Show the Pre-QA panel and let people press Analyse. When off, Analyse "
                   "is disabled; trying a rule on the Rules page still works.", True),
        Definition("release_override", "Override critical findings", "Let a reviewer release a report despite a "
                   "critical finding, with a reason.", True),
        Definition("validation_override", "Override validation", "Let a reviewer analyse a report that breaks its "
                   "schema, with a reason.", settings.validation_override),
        Definition("model_choice", "Choose the model", "Show a model picker next to Analyse, so a reviewer can "
                   "choose another of the allowed models instead of the default.", True),
    ]  # fmt: skip
    return {d.name: d for d in rows}


class Switch(BaseModel):
    name: str
    title: str
    description: str
    on: bool
    report_types: list[str] | None = Field(None, description="On only for these report types; null for every report.")
    default: bool
    changed_by: str | None = None
    changed_at: datetime | None = None


def applies(switch: Switch, report_type: str | None) -> bool:
    """Whether a switch is on for a report of this type (or for the app as a whole, with no type)."""
    if not switch.on:
        return False
    if switch.report_types is None:
        return True
    return report_type is not None and report_type in switch.report_types
