"""The application service: reports, rules and the judge wired together, for the API and the CLI."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel
from sqlalchemy import select as sql_select
from sqlalchemy.orm import sessionmaker

from app import classifier, engine
from app.config import Settings
from app.db import CachedResult, StoredReport
from app.judge import PRICES, ClaudeJudge, JudgementModel, OfflineJudge, cost_usd
from app.reports import Report, load_samples
from app.rules import Bucket, Rule, RuleFileError, file_name, load_rules, parse_rule_file, to_markdown


def make_judge(settings: Settings) -> JudgementModel:
    if settings.preqa_model == "offline":
        return OfflineJudge(delay_seconds=settings.offline_delay_seconds)
    if settings.preqa_model not in PRICES:
        raise ValueError(f"PREQA_MODEL={settings.preqa_model!r} has no price row; choose one of {sorted(PRICES)}")
    return ClaudeJudge(settings.preqa_model, effort=settings.preqa_effort)


class Plan(BaseModel):
    report_id: str
    model: str
    batches: list[list[str]]
    llm_rules: int


class RuleTrial(BaseModel):
    """What a draft rule says about one report, before it is saved."""

    report_id: str
    applies: bool
    finding: engine.Finding | None = None
    model: str
    cost_usd: float = 0


class RuleConflict(ValueError):
    pass


class RuleReadOnly(PermissionError):
    pass


class Review(BaseModel):
    """Every finding for one report, from all three kinds of check."""

    report_id: str
    model: str
    findings: list[engine.Finding]
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    duration_ms: int = 0


def result_hash(findings: list[engine.Finding]) -> str:
    key = sorted((f.rule_id, f.status) for f in findings)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


class PreQaService:
    def __init__(self, settings: Settings, sessions: sessionmaker, judge: JudgementModel | None = None) -> None:
        self.settings = settings
        self.sessions = sessions
        self._rules_lock = threading.Lock()
        self._load_rules()
        self.samples: dict[str, Report] = load_samples(settings.samples_dir)
        self.judge = judge or make_judge(settings)
        self.classifier = classifier.make_classifier(settings.classifier, settings.classifier_model_dir)

    # ---------- Reports ----------

    def list_reports(self) -> list[tuple[Report, str]]:
        """Every report with where it comes from: sample, edited (a changed sample) or uploaded."""
        with self.sessions() as session:
            stored = {row.id: Report(**row.data) for row in session.scalars(sql_select(StoredReport))}
        out = [
            (stored.get(rid, report), "edited" if rid in stored else "sample") for rid, report in self.samples.items()
        ]
        out += [(report, "uploaded") for rid, report in stored.items() if rid not in self.samples]
        return out

    def get_report(self, report_id: str) -> Report | None:
        with self.sessions() as session:
            row = session.get(StoredReport, report_id)
            if row:
                return Report(**row.data)
        return self.samples.get(report_id)

    def save_report(self, report: Report) -> None:
        with self.sessions.begin() as session:
            row = session.get(StoredReport, report.id)
            if row:
                row.data = report.model_dump()
            else:
                session.add(StoredReport(id=report.id, data=report.model_dump()))

    def reset_report(self, report_id: str) -> bool:
        with self.sessions.begin() as session:
            row = session.get(StoredReport, report_id)
            if not row:
                return False
            session.delete(row)
            return True

    # ---------- Rules ----------

    def _load_rules(self) -> None:
        self.rules: list[Rule] = load_rules(self.settings.rules_dir, self.settings.custom_rules_dir)
        self.rules_by_id = {r.id: r for r in self.rules}

    def save_rule(self, draft: Rule, replacing: str | None = None) -> Rule:
        """Write a rule file under CUSTOM_RULES_DIR and reload. Bundled rules are read-only."""
        with self._rules_lock:
            if replacing is not None:
                old = self.rules_by_id.get(replacing)
                if old is None:
                    raise KeyError(replacing)
                if old.source != "custom":
                    raise RuleReadOnly(f"{replacing} is a bundled rule; copy it to a new id to change it")
            else:
                old = None
            if draft.id in self.rules_by_id and draft.id != replacing:
                raise RuleConflict(f"There is already a rule {draft.id}")

            rule = draft.model_copy(update={"source": "custom", "pack": draft.pack or "custom"})
            path = self.settings.custom_rules_dir / rule.pack / file_name(rule)
            path.parent.mkdir(parents=True, exist_ok=True)
            text = to_markdown(rule)
            tmp = path.with_suffix(".md.tmp")
            tmp.write_text(text, encoding="utf-8")
            try:
                parse_rule_file(tmp, pack=rule.pack, source="custom")
            except RuleFileError:
                tmp.unlink()
                raise
            if old is not None:
                old_path = self.settings.custom_rules_dir / old.pack / old.file
                if old_path != path:
                    old_path.unlink(missing_ok=True)
            tmp.replace(path)
            self._load_rules()
            return self.rules_by_id[rule.id]

    def delete_rule(self, rule_id: str) -> None:
        with self._rules_lock:
            rule = self.rules_by_id.get(rule_id)
            if rule is None:
                raise KeyError(rule_id)
            if rule.source != "custom":
                raise RuleReadOnly(f"{rule_id} is a bundled rule and can't be deleted here")
            (self.settings.custom_rules_dir / rule.pack / rule.file).unlink(missing_ok=True)
            self._load_rules()

    def try_rule(self, draft: Rule, report: Report) -> RuleTrial:
        """Run a draft rule against one report, as Analyse would, without saving anything."""
        rule = draft.model_copy(update={"disabled": False, "pack": draft.pack or "custom"})
        base = {"report_id": report.id, "model": self.judge.name}
        if not rule.applies(report.type, report.tags):
            return RuleTrial(**base, applies=False)
        runnable, not_run = engine.select([rule], report)
        if not_run:
            return RuleTrial(**base, applies=True, finding=not_run[0])
        if rule.bucket != Bucket.LLM:
            return RuleTrial(**base, applies=True, finding=engine.quick_checks(report, runnable, self.classifier)[0])
        findings, usage, model = engine.judge_batch(report, runnable, self.judge)
        return RuleTrial(
            **{**base, "model": model},
            applies=True,
            finding=findings[0],
            cost_usd=round(cost_usd(self.judge.name, usage), 6),
        )

    # ---------- Evaluation ----------

    def quick(self, report: Report) -> list[engine.Finding]:
        """Code and text rules, plus every rule that can't run. No model call."""
        runnable, not_run = engine.select(self.rules, report)
        return engine.quick_checks(report, runnable, self.classifier) + not_run

    def plan(self, report: Report) -> Plan:
        runnable, _ = engine.select(self.rules, report)
        batches = engine.plan_batches(runnable, self.settings.batch_max_rules, self.settings.batch_max_chars)
        return Plan(report_id=report.id, model=self.judge.name, batches=batches, llm_rules=sum(map(len, batches)))

    def evaluate(self, report: Report, rule_ids: list[str]) -> engine.BatchResult:
        runnable, _ = engine.select(self.rules, report)
        allowed = {r.id: r for r in runnable if r.bucket == "llm"}
        unknown = [rid for rid in rule_ids if rid not in allowed]
        if unknown:
            raise ValueError(f"not LLM rules that apply to this report: {', '.join(unknown)}")
        rules = [allowed[rid] for rid in rule_ids]

        key = engine.request_key(report, rules, self.judge.name)
        with self.sessions() as session:
            hit = session.get(CachedResult, key)
            if hit:
                return engine.BatchResult(**{**hit.payload, "cached": True, "cost_usd": 0})

        findings, usage, model = engine.judge_batch(report, rules, self.judge)
        result = engine.BatchResult(
            findings=findings,
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cost_usd=round(cost_usd(self.judge.name, usage), 6),
        )
        if not any(f.status == "not_run" for f in findings):
            with self.sessions.begin() as session:
                if not session.get(CachedResult, key):
                    session.add(CachedResult(key=key, payload=result.model_dump(mode="json")))
        return result

    def review(self, report: Report, parallel: int = 3) -> Review:
        """The whole pipeline in one call, for the API's /review and the command line."""
        started = time.monotonic()
        findings = self.quick(report)
        plan = self.plan(report)
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            results = list(pool.map(lambda ids: self.evaluate(report, ids), plan.batches))
        for result in results:
            findings += result.findings
        return Review(
            report_id=report.id,
            model=self.judge.name,
            findings=sort_findings(findings),
            input_tokens=sum(r.input_tokens for r in results),
            output_tokens=sum(r.output_tokens for r in results),
            cost_usd=round(sum(r.cost_usd for r in results), 6),
            duration_ms=int((time.monotonic() - started) * 1000),
        )


STATUS_ORDER = {"flagged": 0, "not_run": 1, "passed": 2}
SEVERITY_ORDER = {"critical": 0, "warning": 1}


def sort_findings(findings: list[engine.Finding]) -> list[engine.Finding]:
    return sorted(findings, key=lambda f: (STATUS_ORDER[f.status], SEVERITY_ORDER.get(f.severity, 9), f.rule_id))
