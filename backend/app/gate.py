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
from typing import Literal

from app.reports import Report

GateState = Literal["blocked", "ready", "released", "stale"]


def report_hash(report: Report) -> str:
    return hashlib.sha256(report.model_dump_json().encode()).hexdigest()


def blocks(finding: dict, blocks_not_run: bool = True) -> bool:
    if finding.get("severity") != "critical":
        return False
    return finding.get("status") == "flagged" or (blocks_not_run and finding.get("status") == "not_run")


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
