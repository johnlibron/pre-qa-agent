"""The release gate: a report is released on one saved run, and only when nothing critical stands.

A finding blocks when its rule is critical and it flagged, or, unless GATE_BLOCKS_NOT_RUN is off,
when a critical check couldn't run (a missing attachment means it wasn't checked). Warnings never
block. Each blocking finding is cleared by fixing the report and analysing again, or by an
override: a named reviewer's decision to release anyway, with a written reason. Overrides belong
to the run, so analysing again starts from that run's findings, and an identical result reuses the
run with its overrides. A release needs the run to be the report's latest and the report to be
exactly what that run checked; once released, the run's gate is closed for good.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field

from app.reports import Report
from app.rules import Rule

GateState = Literal["blocked", "ready", "released", "stale"]


class Checked(BaseModel):
    """Hashes of what a run's findings were worked out from."""

    report: str = Field(pattern=r"^[0-9a-f]{64}$")
    rules: str = Field(pattern=r"^[0-9a-f]{64}$")


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def checked(prepared: Report, rules: list[Rule]) -> Checked:
    """`prepared` is the report as the checks see it, files included; only the rules for its type and
    client count, so a rule for another client doesn't make the run stale."""
    for_type = sorted(
        (
            r.model_dump(mode="json", exclude={"file"})
            for r in rules
            if prepared.type in r.applies_to and (r.clients is None or prepared.client in r.clients)
        ),
        key=lambda r: r["id"],
    )
    return Checked(report=_digest(prepared.model_dump(mode="json")), rules=_digest(for_type))


def blocks(finding: dict, blocks_not_run: bool = True) -> bool:
    if finding.get("severity") != "critical":
        return False
    if finding.get("status") == "not_run":
        return blocks_not_run or bool(finding.get("unanswered"))
    return finding.get("status") == "flagged"


def blockers(findings: list[dict], blocks_not_run: bool = True) -> list[dict]:
    return [f for f in findings if blocks(f, blocks_not_run)]


def state(
    findings: list[dict], overridden: set[str], released: bool, stale_reason: str, blocks_not_run: bool = True
) -> GateState:
    if released:
        return "released"
    if stale_reason:
        return "stale"
    open_ = [f for f in blockers(findings, blocks_not_run) if f["rule_id"] not in overridden]
    return "blocked" if open_ else "ready"
