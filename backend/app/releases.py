"""Rule releases: rule edits are drafts until a release passes the gate and goes live.

The live custom rules are the files under CUSTOM_RULES_DIR, which analysis reads. Edits from the
Rules page go to a full working copy beside it (RULE_DRAFTS_DIR). Publishing runs the gate on the
working copy and, when every check passes, copies it over the live folder and records a release with
a snapshot of every custom rule file, so any earlier release can be restored. Bundled rules ship with
the app and are not part of a release.

The gate, on the working copy against the live rules:
  1. every rule file loads (the same validation as start-up);
  2. no code rule's expression is stale against its body (compiled from a body since edited);
  3. code and classifier rules flag no fewer report findings than the live rules did, over every
     report the app holds: a rule that stops flagging a report it used to flag fails the gate.
     A rule that is deleted or switched off is listed, not failed: that is the change asked for;
  4. the model rule tests pass, with the offline stand-in, against the offline baseline.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app import engine, evals
from app.judge import OfflineJudge
from app.reports import Report
from app.rules import Bucket, Rule, RuleFileError, load_rules

ChangeKind = Literal["added", "changed", "deleted"]


class Change(BaseModel):
    rule_id: str
    kind: ChangeKind
    title: str


class GateCheck(BaseModel):
    name: str
    passed: bool
    details: list[str] = []
    notes: list[str] = []


class GateResult(BaseModel):
    passed: bool
    checks: list[GateCheck]


def snapshot(directory: Path) -> dict[str, str]:
    """Every rule file under a folder, by path relative to it."""
    if not directory.is_dir():
        return {}
    return {
        str(p.relative_to(directory)): p.read_text(encoding="utf-8")
        for p in sorted(directory.rglob("*.md"))
        if p.name.upper() != "README.MD"
    }


def recover(directory: Path) -> None:
    """Finish a swap the process didn't live to finish: the old folder is the last complete copy."""
    old = directory.with_name(f".{directory.name}-old")
    if old.exists() and not directory.exists():
        old.rename(directory)


def write_snapshot(directory: Path, files: dict[str, str]) -> None:
    """Make a folder hold exactly these rule files: built beside it, then swapped in."""
    directory.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{directory.name}-", dir=directory.parent))
    for rel, text in files.items():
        path = staging / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    recover(directory)
    old = directory.with_name(f".{directory.name}-old")
    if old.exists():
        shutil.rmtree(old)
    if directory.exists():
        directory.rename(old)
    staging.rename(directory)
    if old.exists():
        shutil.rmtree(old)


def changes(live: list[Rule], draft: list[Rule]) -> list[Change]:
    """What publishing the working copy would change, by rule id."""
    before = {r.id: r for r in live if r.source == "custom"}
    after = {r.id: r for r in draft if r.source == "custom"}
    out = [Change(rule_id=i, kind="added", title=after[i].title) for i in after if i not in before]
    out += [Change(rule_id=i, kind="deleted", title=before[i].title) for i in before if i not in after]
    out += [
        Change(rule_id=i, kind="changed", title=after[i].title)
        for i in after
        if i in before and after[i].model_dump(exclude={"file"}) != before[i].model_dump(exclude={"file"})
    ]
    return sorted(out, key=lambda c: c.rule_id)


def _catches(rules: list[Rule], reports: list[Report], classifier) -> set[tuple[str, str]]:
    """(report, rule) pairs the code and classifier rules flag."""
    found = set()
    for report in reports:
        runnable, _ = engine.select(rules, report)
        quick = [r for r in runnable if r.bucket != Bucket.LLM]
        for finding in engine.quick_checks(report, quick, classifier):
            if finding.status == "flagged":
                found.add((report.id, finding.rule_id))
    return found


def run_gate(
    rules_dir: Path, draft_dir: Path, live: list[Rule], reports: list[Report], classifier,
    progress: Callable[[str], None] = lambda _: None,
) -> tuple[GateResult, list[Rule]]:  # fmt: skip
    checks = []
    try:
        draft = load_rules(rules_dir, draft_dir)
    except RuleFileError as error:
        checks.append(GateCheck(name="Every rule loads", passed=False, details=[str(error)]))
        return GateResult(passed=False, checks=checks), []
    checks.append(GateCheck(name="Every rule loads", passed=True, notes=[f"{len(draft)} rules"]))

    stale = [f"{r.id}: its body changed after its expression was compiled" for r in draft if r.stale]
    checks.append(GateCheck(name="No stale compiles", passed=not stale, details=stale))

    progress("comparing catches")
    kept = {r.id: r for r in draft if not r.disabled}  # a rule that's still there must still catch
    before, after = _catches(live, reports, classifier), _catches(draft, reports, classifier)
    lost = sorted((rep, rid) for rep, rid in before - after if rid in kept)
    dropped = sorted((rep, rid) for rep, rid in before - after if rid not in kept)
    gained = sorted(after - before)
    checks.append(
        GateCheck(
            name="Code and classifier rules catch no fewer",
            passed=not lost,
            details=[
                f"{rid} no longer flags {rep}" + (" (it is now an LLM rule)" if kept[rid].bucket == Bucket.LLM else "")
                for rep, rid in lost
            ],
            notes=[f"{rid} is removed or switched off: it flagged {rep}" for rep, rid in dropped]
            + [f"{rid} now flags {rep}" for rep, rid in gained]
            + [f"{len(after)} catches over {len(reports)} reports (live: {len(before)})"],
        )
    )

    progress("model rule tests")
    cases = evals.load_cases()
    scores, _, _ = evals.evaluate(draft, cases, OfflineJudge(), runs=1, baseline=evals.read_baseline("offline"))
    failing = [f"{s.rule_id}: {s.failing(offline=True)}" for s in scores if s.failing(offline=True)]
    untested = [f"{r.id} has no model rule tests" for r in draft if r.source == "custom" and r.bucket == Bucket.LLM
                and r.id not in cases]  # fmt: skip
    checks.append(
        GateCheck(
            name="Model rule tests pass (offline)",
            passed=not failing,
            details=failing,
            notes=[f"{len(scores)} rules tested"] + untested,
        )
    )
    return GateResult(passed=all(c.passed for c in checks), checks=checks), draft
