"""Model rule tests: does each LLM rule flag what it should, and only that, with a given judge?

Each rule has made-up cases in ``app/evals/<pack>/<RULE-ID>.yaml``. A case is a sample report with
a few changes and the result a reviewer expects::

    rule: VAL-012
    cases:
      - name: the summary repeats the value on file
        base: VAL-3002
        expect: passed
      - name: the summary has the digits swapped
        base: VAL-3002
        set:
          sections.summary: "Market value as is …: $604,000, as at 18 November 2026."
        expect: flagged

``set`` paths: ``fields.<a>.<b>``, ``sections.<id>``, ``attachments.<name>``, ``tags``.

Every case is judged ``--runs`` times (models aren't deterministic), straight through the judge
with no result cache, and a rule's pass rate is the share of runs that matched. The gate fails a
rule whose rate is under 80%, or 10 points under its baseline for that judge in ``baseline.json``.
The offline stand-in is held to its baseline only: its rough approximations aren't expected to
read like a model, but a change that makes them worse is still caught. Rules the offline stand-in
has no approximation for are skipped for it.

    python -m app.evals                               # the configured judge, 3 runs a case
    python -m app.evals --judge ollama:qwen2.5:7b --rules VAL-009,VAL-013
    python -m app.evals --judge offline --update-baseline
    python -m app.evals --judge gemini:gemini-3.5-flash-lite --runs 1 --pace 5   # the nightly run
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from app import engine
from app.judge import JudgementModel, JudgeUnavailable, Usage, cost_usd
from app.reports import Report, load_samples
from app.rules import Bucket, Rule, load_rules

CASES_DIR = Path(__file__).resolve().parent / "evals"
BASELINE = CASES_DIR / "baseline.json"
# how judge_batch words a rule the judge couldn't be asked about again
UNAVAILABLE = "The model couldn't be asked again:"
FLOOR = 0.80
MAX_DROP = 0.10


class Case(BaseModel):
    name: str
    base: str
    set: dict[str, Any] = Field(default_factory=dict)
    expect: Literal["flagged", "passed"]


class CaseFile(BaseModel):
    rule: str
    cases: list[Case] = Field(min_length=1)


def load_cases(directory: Path = CASES_DIR) -> dict[str, list[Case]]:
    cases: dict[str, list[Case]] = {}
    for path in sorted(directory.glob("*/*.yaml")):
        try:
            parsed = CaseFile(**yaml.safe_load(path.read_text()))
        except Exception as error:  # noqa: BLE001 - name the file, whatever went wrong
            raise ValueError(f"{path}: {error}") from error
        cases.setdefault(parsed.rule, []).extend(parsed.cases)
    return cases


def build_report(case: Case, samples: dict[str, Report]) -> Report:
    """The case's report: its base sample with the changes applied. Files are dropped, so the
    typed attachment text is what the rule reads, and nothing depends on OCR."""
    if case.base not in samples:
        raise ValueError(f"case {case.name!r}: no sample report {case.base}")
    data = copy.deepcopy(samples[case.base].model_dump())
    data.update(files=[], photos=[])
    for path, value in case.set.items():
        head, _, rest = path.partition(".")
        if head == "sections":
            section = next((s for s in data["sections"] if s["id"] == rest), None)
            if section is None:
                raise ValueError(f"case {case.name!r}: {case.base} has no section {rest!r}")
            section["body"] = value
        elif head == "attachments":
            data["attachments"][rest] = value
        elif head == "fields":
            target = data["fields"]
            *parents, leaf = rest.split(".")
            for key in parents:
                target = target.setdefault(key, {})
            target[leaf] = value
        elif head in ("tags", "type", "title"):
            data[head] = value
        else:
            raise ValueError(f"case {case.name!r}: can't set {path!r}")
    return Report(**data)


@dataclass
class RuleScore:
    rule_id: str
    passes: int = 0
    total: int = 0
    baseline: float | None = None
    skipped: str = ""
    partial: str = ""  # the run stopped part-way through this rule's cases
    misses: list[str] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def rate(self) -> float:
        return self.passes / self.total if self.total else 0.0

    def failing(self, offline: bool) -> str:
        if self.skipped or self.partial:
            return ""
        if not offline and self.rate < FLOOR:
            return f"under {FLOOR:.0%}"
        # the baseline is stored to 3 places, so allow for its rounding
        if self.baseline is not None and self.rate < self.baseline - MAX_DROP - 0.0005:
            return f"{(self.baseline - self.rate) * 100:.0f} points under its baseline of {self.baseline:.0%}"
        return ""


class Paced:
    """Waits ``seconds`` before every model call but the first, to stay under a free tier's per-minute limit."""

    def __init__(self, judge: JudgementModel, seconds: float, sleep: Callable[[float], None]) -> None:
        self.name, self.inner, self.seconds, self.sleep, self.started = judge.name, judge, seconds, sleep, False

    def judge(self, report, rules):
        if self.started:
            self.sleep(self.seconds)
        self.started = True
        return self.inner.judge(report, rules)


def evaluate(
    rules: list[Rule],
    cases: dict[str, list[Case]],
    judge: JudgementModel,
    runs: int,
    baseline: dict[str, float] | None = None,
    progress: Callable[[str], None] = lambda _: None,
    pace: float = 0,
    sleep: Callable[[float], None] | None = None,
) -> tuple[list[RuleScore], Usage, str]:
    if pace > 0:
        judge = Paced(judge, pace, sleep or time.sleep)
    samples = load_samples()
    usage = Usage()
    offline = judge.name == "offline"
    scores = []
    for rule in rules:
        if rule.bucket != Bucket.LLM or rule.id not in cases:
            continue
        score = RuleScore(rule.id, baseline=(baseline or {}).get(rule.id))
        scores.append(score)
        if offline and rule.offline is None:
            score.skipped = "no offline approximation"
            continue
        started = time.monotonic()
        for case in cases[rule.id]:
            report = build_report(case, samples)
            for run in range(1 if offline else runs):
                _, not_run = engine.select([rule], report)
                if not_run:
                    raise ValueError(f"{rule.id} case {case.name!r} can't run: {not_run[0].reason}")
                try:
                    findings, used, *_ = engine.judge_batch(report, [rule], judge)
                    usage.add(used)
                    if findings[0].status == "not_run" and UNAVAILABLE in findings[0].reason:
                        raise JudgeUnavailable(findings[0].reason.split(UNAVAILABLE, 1)[1].strip())
                except JudgeUnavailable as error:
                    score.seconds = time.monotonic() - started
                    if not score.total:
                        scores.remove(score)
                    else:
                        score.partial = (
                            f"stopped after {score.total} of {len(cases[rule.id]) * (1 if offline else runs)}"
                        )
                    return scores, usage, f"{rule.id} · {case.name}: {error}"
                got = findings[0].status
                score.total += 1
                if got == case.expect:
                    score.passes += 1
                else:
                    score.misses.append(f"{case.name}: expected {case.expect}, got {got} ({findings[0].reason})")
                progress(f"{rule.id} · {case.name} · run {run + 1}: {got}")
        score.seconds = time.monotonic() - started
    return scores, usage, ""


def read_baseline(judge_name: str, path: Path | None = None) -> dict[str, float]:
    path = path or BASELINE
    return json.loads(path.read_text()).get(judge_name, {}) if path.exists() else {}


def write_baseline(judge_name: str, scores: list[RuleScore], path: Path | None = None) -> None:
    path = path or BASELINE
    data = json.loads(path.read_text()) if path.exists() else {}
    data.setdefault(judge_name, {}).update({s.rule_id: round(s.rate, 3) for s in scores if not s.skipped})
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    from app.config import Settings
    from app.service import make_judge

    settings = Settings()
    parser = argparse.ArgumentParser(prog="python -m app.evals", description=__doc__.split("\n")[0])
    parser.add_argument("--judge", default=settings.preqa_model, help="offline, ollama:<m>, gemini:<m> or a Claude id")
    parser.add_argument("--runs", type=int, default=3, help="runs per case (the offline stand-in always runs once)")
    parser.add_argument("--rules", default="", help="comma-separated rule ids (default: every rule with cases)")
    parser.add_argument("--update-baseline", action="store_true", help="record these rates as the judge's baseline")
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    parser.add_argument("--quiet", action="store_true", help="no progress lines")
    parser.add_argument(
        "--pace", type=float, default=0, help="seconds between model calls, for rate-limited free tiers"
    )
    args = parser.parse_args(argv)

    judge = make_judge(settings.model_copy(update={"preqa_model": args.judge, "offline_delay_seconds": 0}))
    wanted = {r.strip() for r in args.rules.split(",") if r.strip()}
    rules = [r for r in load_rules(settings.rules_dir) if not r.disabled and (not wanted or r.id in wanted)]
    progress = (lambda _: None) if args.quiet or args.json else (lambda line: print("  " + line, file=sys.stderr))
    started = time.monotonic()
    scores, usage, stopped = evaluate(
        rules, load_cases(), judge, args.runs, read_baseline(judge.name), progress, pace=args.pace
    )
    offline = judge.name == "offline"
    failing = {s.rule_id: reason for s in scores if (reason := s.failing(offline))}

    if args.json:
        print(json.dumps([{**s.__dict__, "rate": s.rate, "failing": failing.get(s.rule_id, "")} for s in scores]))
    else:
        print(f"Model rule tests · judge {judge.name} · {args.runs if not offline else 1} run(s) a case")
        for s in scores:
            if s.skipped:
                print(f"  SKIP {s.rule_id}  {s.skipped}")
                continue
            base = f" (baseline {s.baseline:.0%})" if s.baseline is not None else ""
            mark = "PART" if s.partial else "FAIL" if s.rule_id in failing else "ok  "
            note = f", {s.partial}" if s.partial else ""
            print(f"  {mark} {s.rule_id}  {s.passes}/{s.total} = {s.rate:.0%}{base}{note}  {s.seconds:.1f} s")
            for miss in dict.fromkeys(s.misses):
                print(f"         - {miss}")
        spent = cost_usd(judge.name, usage)
        tokens = f"{usage.input_tokens + usage.cache_read_tokens} in / {usage.output_tokens} out tokens"
        print(f"{len(failing)} failing · {time.monotonic() - started:.0f} s · {tokens} · US${spent:.4f}")
    if stopped:
        print(f"Stopped early, the judge is unavailable: {stopped}", file=sys.stderr)
        return 1
    if args.update_baseline:
        write_baseline(judge.name, scores)
        print(f"Baseline for {judge.name} written to {BASELINE}", file=sys.stderr)
        return 0
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
