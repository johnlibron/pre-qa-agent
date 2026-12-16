"""HTTP API for the Pre-QA agent."""

from __future__ import annotations

import csv
import io
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import documents, engine, gate
from app.compiler import Compiled, CompileError
from app.config import Settings, settings
from app.db import Feedback, Override, Release, Run, RunCheck, make_sessionmaker
from app.judge import SYSTEM_PROMPT, JudgementModel, JudgeUnavailable
from app.reports import Report
from app.rules import Bucket, Rule, RuleFileError, Severity, ValueCheck, to_markdown
from app.service import (
    FileError,
    FileInfo,
    Plan,
    PreQaService,
    Review,
    RuleConflict,
    RuleReadOnly,
    RuleTrial,
    result_hash,
    sort_findings,
)


class ReportSummary(BaseModel):
    id: str
    title: str
    type: str
    tags: list[str]
    note: str
    source: Literal["sample", "edited", "uploaded"]


class ReportPage(BaseModel):
    number: int
    id: str
    title: str
    body: str


class ReportDetail(BaseModel):
    report: Report
    source: Literal["sample", "edited", "uploaded"]
    pages: list[ReportPage]
    inputs: list[str]
    files: list[FileInfo]


class RuleOut(BaseModel):
    id: str
    title: str
    bucket: str
    severity: str
    pack: str
    section: str | None
    applies_to: list[str]
    tags: list[str] | None
    requires: list[str]
    disabled: bool
    wording: str
    when: object | None
    value_check: dict | None
    has_offline: bool
    offline: dict | None
    body: str
    file: str
    prose_hash: str
    compiled_from: str | None
    stale: bool
    source: Literal["bundled", "custom"]
    markdown: str


class RuleDraft(BaseModel):
    """A rule as written in the web app: the same fields as a rule file's frontmatter, plus its body."""

    id: str
    title: str
    bucket: Bucket
    severity: Severity
    pack: str = Field("custom", pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    section: str | None = None
    applies_to: list[str] = Field(min_length=1)
    tags: list[str] | None = None
    requires: list[str] = Field(default_factory=list)
    disabled: bool = False
    when: object | None = None
    compiled_from: str | None = None
    value_check: ValueCheck | None = None
    offline: dict | None = None
    wording: str = Field(min_length=1)
    body: str = ""

    def to_rule(self) -> Rule:
        try:
            return Rule(**self.model_dump(exclude_none=True), source="custom")
        except ValidationError as error:
            raise HTTPException(422, "; ".join(_validation_message(e) for e in error.errors())) from error


class CompileRequest(BaseModel):
    """A rule in words, for the compiler: what it checks, and which reports it applies to."""

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=10, max_length=4000)
    applies_to: list[str] = Field(min_length=1, max_length=10)
    tags: list[str] | None = None
    requires: list[str] = Field(default_factory=list)
    severity: Severity = Severity.WARNING
    wording: str = Field("", max_length=300)

    def to_rule(self) -> Rule:
        data = self.model_dump(exclude_none=True)
        return Rule(**{**data, "wording": self.wording or self.title}, id="NEW-001", bucket=Bucket.LLM)


class TryRule(BaseModel):
    rule: RuleDraft
    report_id: str


def _validation_message(error: dict) -> str:
    where = ".".join(str(part) for part in error.get("loc", ()))
    message = str(error.get("msg", "")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


class EvaluateRequest(BaseModel):
    report_id: str
    rule_ids: list[str] = Field(min_length=1, max_length=50)


class ReportRef(BaseModel):
    report_id: str


class QuickResult(BaseModel):
    report_id: str
    findings: list[engine.Finding]
    checked: gate.Checked = Field(description="What these findings were worked out from; send it back with the run.")


class SaveRun(BaseModel):
    report_id: str
    model: str
    findings: list[engine.Finding]
    checked: gate.Checked | None = Field(
        None, description="From the quick checks that began this run; without it, the report as it is now."
    )
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    duration_ms: int = 0


class FeedbackIn(BaseModel):
    rule_id: str
    mark: Literal["wrong", "fixed", "useful"]
    note: str | None = Field(None, max_length=500)


class FeedbackOut(FeedbackIn):
    id: str
    created_at: datetime


class RunOut(BaseModel):
    id: str
    created_at: datetime
    report_id: str
    report_title: str
    model: str
    flagged_critical: int
    flagged_warning: int
    passed: int
    not_run: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: int
    duplicate: bool = False
    findings: list[engine.Finding]
    feedback: list[FeedbackOut]
    overrides: list[OverrideOut] = Field(default_factory=list)
    released: ReleaseOut | None = None


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


def committed(session, conflict: str) -> None:
    """Write now; a row another request wrote after this one's checks ran becomes a 409, not a 500."""
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, conflict) from None


class OverrideIn(BaseModel):
    """Release despite one blocking finding: who decides, and why it's safe."""

    rule_id: str
    by: Name
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class OverrideOut(BaseModel):
    rule_id: str
    by: str
    reason: str
    created_at: datetime


class ReleaseIn(BaseModel):
    by: Name


class ReleaseOut(BaseModel):
    by: str
    released_at: datetime


class Blocker(BaseModel):
    rule_id: str
    title: str
    message: str
    status: str
    override: OverrideOut | None = None


class GateOut(BaseModel):
    run_id: str
    report_id: str
    state: gate.GateState
    reason: str = Field("", description="Why the gate is stale, in words.")
    blockers: list[Blocker]
    open: int = Field(description="Blocking findings not yet overridden.")
    released: ReleaseOut | None = None
    override_min_reason: int


class AppInfo(BaseModel):
    model: str
    offline: bool
    rules: int
    llm_rules: int
    packs: list[str]
    report_types: list[str]
    batch_max_rules: int
    classifier: str
    ocr: str | None
    system_prompt: str


def _rule_out(rule: Rule) -> RuleOut:
    return RuleOut(
        **rule.model_dump(
            include={
                "id",
                "title",
                "pack",
                "section",
                "applies_to",
                "tags",
                "requires",
                "disabled",
                "wording",
                "when",
                "compiled_from",
                "body",
                "file",
            }
        ),  # fmt: skip
        stale=rule.stale,
        bucket=rule.bucket,
        severity=rule.severity,
        value_check=rule.value_check.model_dump() if rule.value_check else None,
        source=rule.source,
        markdown=to_markdown(rule),
        offline=rule.offline.model_dump(mode="json", exclude_none=True) if rule.offline else None,
        has_offline=rule.offline is not None,
        prose_hash=rule.prose_hash,
    )


def _run_out(run: Run, duplicate: bool = False) -> RunOut:
    return RunOut(
        **{
            c: getattr(run, c)
            for c in RunOut.model_fields
            if c not in {"duplicate", "findings", "feedback", "overrides", "released"}
        },
        duplicate=duplicate,
        findings=[engine.Finding(**f) for f in run.findings],
        feedback=[
            FeedbackOut(id=fb.id, created_at=fb.created_at, rule_id=fb.rule_id, mark=fb.mark, note=fb.note)
            for fb in run.feedback
        ],  # fmt: skip
        overrides=[_override_out(o) for o in run.overrides],
        released=ReleaseOut(by=run.release.by, released_at=run.release.released_at) if run.release else None,
    )


def _override_out(o: Override) -> OverrideOut:
    return OverrideOut(rule_id=o.rule_id, by=o.by, reason=o.reason, created_at=o.created_at)


def create_app(config: Settings = settings, judge: JudgementModel | None = None) -> FastAPI:
    sessions = make_sessionmaker(config.database_url)
    service = PreQaService(config, sessions, judge)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service
        if config.warm_files:
            threading.Thread(target=service.warm, name="read-sample-files", daemon=True).start()
        yield

    app = FastAPI(
        title="Pre-QA Agent API",
        version="0.1.0",
        lifespan=lifespan,
        description="Checks a report against compliance rules before a reviewer sees it: "
        "code first, a text classifier for yes/no questions, and an LLM only where judgement is needed.",
    )

    @app.exception_handler(JudgeUnavailable)
    async def judge_unavailable(_: Request, error: JudgeUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(error)})

    app.add_middleware(CORSMiddleware, allow_origins=config.cors_origins, allow_methods=["*"], allow_headers=["*"])

    def report_or_404(report_id: str) -> Report:
        report = service.get_report(report_id)
        if report is None:
            raise HTTPException(404, f"No report {report_id}")
        return report

    @app.get("/up", tags=["meta"])
    def up() -> dict:
        return {"status": "ok"}

    @app.get("/info", tags=["meta"])
    def info() -> AppInfo:
        return AppInfo(
            model=service.judge.name,
            offline=service.judge.name == "offline",
            rules=len(service.rules),
            llm_rules=sum(r.bucket == "llm" for r in service.rules),
            packs=sorted({r.pack for r in service.rules if r.pack}),
            report_types=sorted({t for r in service.rules for t in r.applies_to}),
            batch_max_rules=config.batch_max_rules,
            classifier=service.classifier.name,
            ocr=f"tesseract {version}" if (version := documents.tesseract_version()) else None,
            system_prompt=SYSTEM_PROMPT,
        )

    # ---------- Reports ----------

    @app.get("/reports", tags=["reports"])
    def list_reports() -> list[ReportSummary]:
        return [
            ReportSummary(id=r.id, title=r.title, type=r.type, tags=r.tags, note=r.note, source=source)
            for r, source in service.list_reports()
        ]

    @app.get("/reports/{report_id}", tags=["reports"])
    def get_report(report_id: str) -> ReportDetail:
        report = report_or_404(report_id)
        source = dict((r.id, s) for r, s in service.list_reports())[report_id]
        pages = [ReportPage(number=n, id=s.id, title=s.title, body=s.body) for n, s in enumerate(report.sections, 1)]
        files = service.list_files(report)
        inputs = sorted(service.prepared(report).available_inputs())
        return ReportDetail(report=report, source=source, pages=pages, inputs=inputs, files=files)

    @app.put("/reports/{report_id}", tags=["reports"])
    def put_report(report_id: str, report: Report) -> ReportDetail:
        if report.id != report_id:
            raise HTTPException(422, "The report id in the body must match the URL")
        service.save_report(report)
        return get_report(report_id)

    @app.delete("/reports/{report_id}", tags=["reports"], status_code=204)
    def reset_report(report_id: str) -> None:
        """Undo edits to a sample, or delete an uploaded report."""
        if not service.reset_report(report_id):
            raise HTTPException(404, f"No saved changes for {report_id}")

    # ---------- Files: documents and photos ----------

    @app.get("/reports/{report_id}/files", tags=["files"])
    def list_files(report_id: str) -> list[FileInfo]:
        """A report's documents and photos, with the text and date stamps read from them."""
        return service.list_files(report_or_404(report_id))

    @app.post("/reports/{report_id}/files", tags=["files"], status_code=201)
    def upload_file(
        report_id: str,
        file: Annotated[UploadFile, File()],
        kind: Annotated[Literal["document", "photo"], Form()] = "document",
        attachment: Annotated[str | None, Form()] = None,
        caption: Annotated[str, Form()] = "",
    ) -> FileInfo:
        """Attach a document (PDF, image or text: its text becomes the named attachment) or a photo
        (its date stamp is read). Scans are read with Tesseract OCR."""
        report = report_or_404(report_id)
        try:
            return service.add_file(report, file.file.read(), file.filename or "upload", kind, attachment, caption)
        except FileError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/reports/{report_id}/files/{file_id}/content", tags=["files"])
    def file_content(report_id: str, file_id: str) -> Response:
        """The original file, as uploaded."""
        found = service.file_content(report_or_404(report_id), file_id)
        if found is None:
            raise HTTPException(404, f"No file {file_id} on {report_id}")
        data, content_type, filename = found
        safe = "".join(c for c in filename if c.isalnum() or c in "._- ") or "file"
        return Response(data, media_type=content_type, headers={"Content-Disposition": f'inline; filename="{safe}"'})

    @app.delete("/reports/{report_id}/files/{file_id}", tags=["files"], status_code=204)
    def delete_file(report_id: str, file_id: str) -> None:
        if file_id.startswith("sample-"):
            raise HTTPException(403, "Files that ship with a sample can't be deleted")
        if not service.delete_file(report_or_404(report_id), file_id):
            raise HTTPException(404, f"No file {file_id} on {report_id}")

    # ---------- Rules ----------

    @app.get("/rules", tags=["rules"])
    def list_rules(report_type: str | None = None) -> list[RuleOut]:
        return [_rule_out(r) for r in service.rules if report_type is None or report_type in r.applies_to]

    @app.get("/rules/{rule_id}", tags=["rules"])
    def get_rule(rule_id: str) -> RuleOut:
        rule = service.rules_by_id.get(rule_id)
        if rule is None:
            raise HTTPException(404, f"No rule {rule_id}")
        return _rule_out(rule)

    @app.post("/rules", tags=["rules"], status_code=201)
    def create_rule(draft: RuleDraft) -> RuleOut:
        """Write a new rule. It is validated like a rule file, saved under CUSTOM_RULES_DIR and used at once."""
        try:
            return _rule_out(service.save_rule(draft.to_rule()))
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        except RuleFileError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/rules/compile", tags=["rules"])
    def compile_rule(body: CompileRequest) -> Compiled:
        """Turn a rule written in words into an expression, with the model, and try it on the sample
        reports. Saves nothing: review the expression, then save the rule."""
        try:
            return service.compile_rule(body.to_rule())
        except CompileError as error:
            raise HTTPException(422, f"The rule couldn't be compiled: {error}") from error

    @app.post("/rules/try", tags=["rules"])
    def try_rule(body: TryRule) -> RuleTrial:
        """Run a draft rule against one report without saving it. An LLM rule calls the judge."""
        return service.try_rule(body.rule.to_rule(), report_or_404(body.report_id))

    @app.put("/rules/{rule_id}", tags=["rules"])
    def update_rule(rule_id: str, draft: RuleDraft) -> RuleOut:
        """Change one of your own rules. Bundled rules are read-only: copy one to a new id instead."""
        try:
            return _rule_out(service.save_rule(draft.to_rule(), replacing=rule_id))
        except KeyError as error:
            raise HTTPException(404, f"No rule {rule_id}") from error
        except RuleReadOnly as error:
            raise HTTPException(403, str(error)) from error
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        except RuleFileError as error:
            raise HTTPException(422, str(error)) from error

    @app.delete("/rules/{rule_id}", tags=["rules"], status_code=204)
    def delete_rule(rule_id: str) -> None:
        """Delete one of your own rules."""
        try:
            service.delete_rule(rule_id)
        except KeyError as error:
            raise HTTPException(404, f"No rule {rule_id}") from error
        except RuleReadOnly as error:
            raise HTTPException(403, str(error)) from error

    # ---------- Evaluation ----------

    @app.post("/evaluations/quick", tags=["evaluation"])
    def quick(body: ReportRef) -> QuickResult:
        """Decide every code and text rule, and list the rules that can't run. No model call."""
        report = report_or_404(body.report_id)
        findings, checked = service.quick_checked(report)
        return QuickResult(report_id=report.id, findings=sort_findings(findings), checked=checked)

    @app.post("/evaluations/plan", tags=["evaluation"])
    def plan(body: ReportRef) -> Plan:
        """Which LLM rules apply, split into batches. Calls no model."""
        return service.plan(report_or_404(body.report_id))

    @app.post("/evaluations", tags=["evaluation"])
    def evaluate(body: EvaluateRequest) -> engine.BatchResult:
        """Judge one batch of LLM rules. Identical requests come from the result cache."""
        report = report_or_404(body.report_id)
        try:
            return service.evaluate(report, body.rule_ids)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/review", tags=["evaluation"])
    def review(body: ReportRef) -> Review:
        """Every check in one call: quick checks, then the LLM batches in parallel."""
        return service.review(report_or_404(body.report_id))

    @app.post("/review/inline", tags=["evaluation"])
    def review_inline(report: Report) -> Review:
        """Review a report sent in the body, without storing it."""
        return service.review(report)

    # ---------- Runs ----------

    @app.post("/runs", tags=["runs"], status_code=201)
    def save_run(body: SaveRun) -> RunOut:
        """Save a finished run. An identical result to the report's last run adds nothing new."""
        report = report_or_404(body.report_id)
        findings = sort_findings(body.findings)
        digest = result_hash(findings)
        with sessions.begin() as session:
            last = session.scalars(
                select(Run).where(Run.report_id == report.id).order_by(Run.created_at.desc()).limit(1)
            ).first()
            checked = body.checked or service.checked(report)
            if last and last.result_hash == digest:
                before = session.get(RunCheck, last.id)
                if last.release is None:  # the same result holds for what was checked this time
                    session.merge(RunCheck(run_id=last.id, report_hash=checked.report, rules_hash=checked.rules))
                    return _run_out(last, duplicate=True)
                if before and (before.report_hash, before.rules_hash) == (checked.report, checked.rules):
                    return _run_out(last, duplicate=True)
                # released, and the report or its rules changed since: this is a new run
            flagged = [f for f in findings if f.status == "flagged"]
            run = Run(
                report_id=report.id,
                report_title=report.title,
                model=body.model,
                result_hash=digest,
                flagged_critical=sum(f.severity == "critical" for f in flagged),
                flagged_warning=sum(f.severity == "warning" for f in flagged),
                passed=sum(f.status == "passed" for f in findings),
                not_run=sum(f.status == "not_run" for f in findings),
                input_tokens=body.input_tokens,
                output_tokens=body.output_tokens,
                cost_usd=body.cost_usd,
                duration_ms=body.duration_ms,
                findings=[f.model_dump(mode="json") for f in findings],
            )
            session.add(run)
            session.flush()
            session.add(RunCheck(run_id=run.id, report_hash=checked.report, rules_hash=checked.rules))
            session.flush()
            session.refresh(run)
            return _run_out(run)

    @app.get("/runs", tags=["runs"])
    def list_runs(report_id: str | None = None, limit: int = Query(50, ge=1, le=500)) -> list[RunOut]:
        with sessions() as session:
            query = select(Run).order_by(Run.created_at.desc()).limit(limit)
            if report_id:
                query = query.where(Run.report_id == report_id)
            return [_run_out(run) for run in session.scalars(query)]

    @app.get("/runs/export.csv", tags=["runs"])
    def export_runs() -> StreamingResponse:
        """One row per finding of every saved run, with the latest reviewer mark."""
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["run_id", "run_at", "report_id", "model", "rule_id", "severity", "status",
                         "decided_by", "page", "message", "reason", "evidence", "reviewer_mark", "override_by",
                         "override_reason", "released_by", "released_at"])  # fmt: skip
        with sessions() as session:
            for run in session.scalars(select(Run).order_by(Run.created_at)):
                marks = {fb.rule_id: fb.mark for fb in run.feedback}
                overrides = {o.rule_id: o for o in run.overrides}
                released = [run.release.by, run.release.released_at.isoformat()] if run.release else ["", ""]
                for f in run.findings:
                    writer.writerow([run.id, run.created_at.isoformat(), run.report_id, run.model, f["rule_id"],
                                     f["severity"], f["status"], f.get("decided_by") or "", f.get("page") or "",
                                     f["message"], f.get("reason", ""), f.get("evidence", ""),
                                     marks.get(f["rule_id"], ""),
                                     getattr(overrides.get(f["rule_id"]), "by", ""),
                                     getattr(overrides.get(f["rule_id"]), "reason", ""), *released])  # fmt: skip
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="preqa-runs.csv"'},
        )

    @app.get("/runs/{run_id}", tags=["runs"])
    def get_run(run_id: str) -> RunOut:
        with sessions() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise HTTPException(404, f"No run {run_id}")
            return _run_out(run)

    @app.post("/runs/{run_id}/feedback", tags=["runs"], status_code=201)
    def add_feedback(run_id: str, body: FeedbackIn) -> FeedbackOut:
        """A reviewer's mark on one finding: wrong (false alarm or miss), fixed, or useful."""
        with sessions.begin() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise HTTPException(404, f"No run {run_id}")
            if body.rule_id not in {f["rule_id"] for f in run.findings}:
                raise HTTPException(422, f"Run {run_id} has no finding for {body.rule_id}")
            fb = Feedback(run_id=run_id, rule_id=body.rule_id, mark=body.mark, note=body.note)
            session.add(fb)
            session.flush()
            return FeedbackOut(id=fb.id, created_at=fb.created_at, rule_id=fb.rule_id, mark=fb.mark, note=fb.note)

    def stale_reason(session, run: Run) -> str:
        recorded = session.get(RunCheck, run.id)
        if recorded is None:
            return "This run was saved before the release gate existed. Analyse again to use it."
        latest = session.scalars(
            select(Run).where(Run.report_id == run.report_id).order_by(Run.created_at.desc()).limit(1)
        ).first()
        if latest is not None and latest.id != run.id:
            return "A newer analysis of this report exists. Use that one."
        report = service.get_report(run.report_id)
        if report is None:
            return "The report no longer exists."
        now = service.checked(report)
        if now.report != recorded.report_hash:
            return "The report or its files changed after this run. Analyse again."
        if now.rules != recorded.rules_hash:
            return "The rules for this report changed after this run. Analyse again."
        return ""

    def gate_out(session, run: Run) -> GateOut:
        overrides = {o.rule_id: _override_out(o) for o in run.overrides}
        found = gate.blockers(run.findings, config.gate_blocks_not_run)
        reason = "" if run.release else stale_reason(session, run)
        return GateOut(
            run_id=run.id,
            report_id=run.report_id,
            state=gate.state(run.findings, set(overrides), run.release is not None, reason, config.gate_blocks_not_run),
            reason=reason,
            blockers=[
                Blocker(
                    rule_id=f["rule_id"],
                    title=f["title"],
                    message=f["message"],
                    status=f["status"],
                    override=overrides.get(f["rule_id"]),
                )
                for f in found
            ],  # fmt: skip
            open=sum(f["rule_id"] not in overrides for f in found),
            released=ReleaseOut(by=run.release.by, released_at=run.release.released_at) if run.release else None,
            override_min_reason=config.override_min_reason,
        )

    def run_or_404(session, run_id: str) -> Run:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, f"No run {run_id}")
        return run

    def refuse_if_closed(session, run: Run) -> None:
        if run.release is not None:
            raise HTTPException(409, f"Run {run.id} was released by {run.release.by}; its gate is closed.")
        if reason := stale_reason(session, run):
            raise HTTPException(409, reason)

    @app.get("/runs/{run_id}/gate", tags=["gate"])
    def get_gate(run_id: str) -> GateOut:
        """Whether this run can release the report: blocked, ready, released, or stale."""
        with sessions() as session:
            return gate_out(session, run_or_404(session, run_id))

    @app.post("/runs/{run_id}/overrides", tags=["gate"], status_code=201)
    def add_override(run_id: str, body: OverrideIn) -> GateOut:
        """Release despite one blocking finding. Needs a name and a reason; it's recorded with the run."""
        with sessions.begin() as session:
            run = run_or_404(session, run_id)
            refuse_if_closed(session, run)
            if body.rule_id not in {f["rule_id"] for f in gate.blockers(run.findings, config.gate_blocks_not_run)}:
                raise HTTPException(422, f"{body.rule_id} isn't blocking this run, so there's nothing to override.")
            if len(body.reason) < config.override_min_reason:
                raise HTTPException(
                    422, f"Say why it's safe to release anyway, in at least {config.override_min_reason} characters."
                )
            if any(o.rule_id == body.rule_id for o in run.overrides):
                raise HTTPException(409, f"{body.rule_id} is already overridden on this run.")
            session.add(Override(run_id=run.id, rule_id=body.rule_id, by=body.by, reason=body.reason))
            committed(session, f"{body.rule_id} is already overridden on this run.")
            session.refresh(run)
            return gate_out(session, run)

    @app.delete("/runs/{run_id}/overrides/{rule_id}", tags=["gate"])
    def withdraw_override(run_id: str, rule_id: str) -> GateOut:
        """Take an override back, while the gate is open."""
        with sessions.begin() as session:
            run = run_or_404(session, run_id)
            refuse_if_closed(session, run)
            override = next((o for o in run.overrides if o.rule_id == rule_id), None)
            if override is None:
                raise HTTPException(404, f"{rule_id} isn't overridden on this run.")
            session.delete(override)
            session.flush()
            session.refresh(run)
            return gate_out(session, run)

    @app.post("/runs/{run_id}/release", tags=["gate"], status_code=201)
    def release(run_id: str, body: ReleaseIn) -> GateOut:
        """Release the report on this run: only when every blocking finding is fixed or overridden."""
        with sessions.begin() as session:
            run = run_or_404(session, run_id)
            refuse_if_closed(session, run)
            current = gate_out(session, run)
            if current.state != "ready":
                names = ", ".join(b.rule_id for b in current.blockers if b.override is None)
                raise HTTPException(409, f"Not released: {current.open} blocking finding(s) still open ({names}).")
            session.add(Release(run_id=run.id, by=body.by))
            committed(session, f"Run {run.id} was just released by someone else.")
            session.refresh(run)
            return gate_out(session, run)

    return app


app = create_app()
