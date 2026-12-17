"""HTTP API for the Pre-QA agent."""

from __future__ import annotations

import csv
import io
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import documents, engine, gate, releases, switches, validation
from app.compiler import Compiled, CompileError
from app.config import Settings, settings
from app.db import Feedback, Override, Release, RuleRelease, Run, RunCheck, ValidationOverride, make_sessionmaker
from app.judge import SYSTEM_PROMPT, JudgementModel, JudgeUnavailable
from app.reports import Report
from app.rules import Bucket, Clients, Rule, RuleFileError, Severity, ValueCheck, to_markdown
from app.service import (
    FileError,
    FileInfo,
    Plan,
    PreQaService,
    Review,
    RuleConflict,
    RuleReadOnly,
    RuleTrial,
    UnknownModel,
    result_hash,
    sort_findings,
)


class ReportSummary(BaseModel):
    id: str
    title: str
    type: str
    tags: list[str]
    client: str | None = None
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
    record: dict[str, Any] = Field(
        default_factory=dict, description="The report as the code checks read it, for the browser to run them offline."
    )
    whole_floats: list[list[str | int]] = Field(
        default_factory=list, description="The path in `record` to each float that is a whole number (10.0)."
    )


class RuleOut(BaseModel):
    id: str
    title: str
    bucket: str
    severity: str
    pack: str
    section: str | None
    applies_to: list[str]
    tags: list[str] | None
    clients: list[str] | None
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
    release: Literal["live", "added", "changed", "deleted"] = Field(
        "live", description="In the working copy: how this rule differs from the live rules."
    )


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
    clients: Clients | None = None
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
    clients: Clients | None = None
    model: str | None = Field(None, description="A model from /info's models; the default when left out.")
    requires: list[str] = Field(default_factory=list)
    severity: Severity = Severity.WARNING
    wording: str = Field("", max_length=300)

    def to_rule(self) -> Rule:
        data = self.model_dump(exclude_none=True, exclude={"model"})
        return Rule(**{**data, "wording": self.wording or self.title}, id="NEW-001", bucket=Bucket.LLM)


class TryRule(BaseModel):
    rule: RuleDraft
    report_id: str
    model: str | None = Field(None, description="A model from /info's models; the default when left out.")


def _validation_message(error: dict) -> str:
    where = ".".join(str(part) for part in error.get("loc", ()))
    message = str(error.get("msg", "")).removeprefix("Value error, ")
    return f"{where}: {message}" if where else message


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


class ValidationOverrideIn(BaseModel):
    by: Name
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class ValidationOverrideOut(BaseModel):
    by: str
    reason: str
    problems: list[validation.Problem]
    created_at: datetime


class ValidationOut(BaseModel):
    report_id: str
    valid: bool
    problems: list[validation.Problem]
    can_override: bool = Field(description="Whether a reviewer may analyse it anyway, with a reason.")
    override_min_reason: int


OVERRIDE_FIELD = Field(None, description="Analyse a report that breaks its schema anyway: who, and why.")


class EvaluateRequest(BaseModel):
    report_id: str
    rule_ids: list[str] = Field(min_length=1, max_length=50)
    validation_override: ValidationOverrideIn | None = OVERRIDE_FIELD
    model: str | None = Field(None, description="A model from /info's models; the default when left out.")


class ReportRef(BaseModel):
    report_id: str
    validation_override: ValidationOverrideIn | None = OVERRIDE_FIELD
    model: str | None = Field(None, description="A model from /info's models; the default when left out.")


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
    validation_override: ValidationOverrideIn | None = OVERRIDE_FIELD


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
    validation_override: ValidationOverrideOut | None = None


def committed(session, conflict: str) -> None:
    """Write now; a row another request wrote after this one's checks ran becomes a 409, not a 500."""
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, conflict) from None


class OverrideAllIn(BaseModel):
    """Release despite every blocking finding still open: who decides, and why it's safe for all of them."""

    by: Name
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
    rule_ids: Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=500)]
    """The open findings the reviewer was shown; refused if they no longer match what is open."""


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
    can_override: bool = Field(True, description="Whether the release-override switch is on for this report.")


class SwitchIn(BaseModel):
    on: bool
    report_types: list[Annotated[str, StringConstraints(min_length=1, max_length=80)]] | None = Field(
        None, min_length=1, description="On only for these report types; leave out for every report."
    )
    by: Name


class Features(BaseModel):
    """The switches as they apply to one report, for the panel."""

    report_id: str
    pre_qa: bool
    release_override: bool
    validation_override: bool
    models: list[str] = Field(description="The models an analysis of this report may choose; the default first.")


class AppInfo(BaseModel):
    model: str
    models: list[str] = Field(description="Every model a request may choose; the first is the default.")
    fallback_model: str | None = Field(None, description="Answers when the chosen model can't be reached.")
    offline: bool
    rules: int
    llm_rules: int
    packs: list[str]
    report_types: list[str]
    batch_max_rules: int
    classifier: str
    ocr: str | None
    system_prompt: str


class RuleReleaseIn(BaseModel):
    by: Name
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class RuleRollbackIn(BaseModel):
    by: Name


class RuleReleaseOut(BaseModel):
    id: int
    created_at: datetime
    by: str
    note: str
    kind: str
    rules: int
    changes: list[releases.Change]
    gate: releases.GateResult | None


class RuleReleases(BaseModel):
    live: int = Field(description="The release analysis uses now.")
    pending: list[releases.Change] = Field(description="Edits in the working copy, not yet released.")
    releases: list[RuleReleaseOut]


class PublishOut(BaseModel):
    release: RuleReleaseOut | None = Field(description="The new release, or null when the gate refused it.")
    gate: releases.GateResult


def _release_out(release: RuleRelease) -> RuleReleaseOut:
    return RuleReleaseOut(
        id=release.id, created_at=release.created_at, by=release.by, note=release.note, kind=release.kind,
        rules=len(release.files), changes=release.changes or [], gate=release.gate,
    )  # fmt: skip


def _cell(value):
    """A CSV cell a spreadsheet won't run: text starting like a formula gets a leading quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _rule_out(rule: Rule, release: str = "live") -> RuleOut:
    return RuleOut(
        release=release,
        **rule.model_dump(
            include={
                "id",
                "title",
                "pack",
                "section",
                "applies_to",
                "tags",
                "clients",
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
            if c not in {"duplicate", "findings", "feedback", "overrides", "released", "validation_override"}
        },
        duplicate=duplicate,
        findings=[engine.Finding(**f) for f in run.findings],
        feedback=[
            FeedbackOut(id=fb.id, created_at=fb.created_at, rule_id=fb.rule_id, mark=fb.mark, note=fb.note)
            for fb in run.feedback
        ],  # fmt: skip
        overrides=[_override_out(o) for o in run.overrides],
        released=ReleaseOut(by=run.release.by, released_at=run.release.released_at) if run.release else None,
        validation_override=_validation_override_out(run.validation_override),
    )


def _validation_override_out(v: ValidationOverride | None) -> ValidationOverrideOut | None:
    if v is None:
        return None
    return ValidationOverrideOut(by=v.by, reason=v.reason, problems=v.problems, created_at=v.created_at)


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

    @app.exception_handler(UnknownModel)
    async def unknown_model(_: Request, error: UnknownModel) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.exception_handler(JudgeUnavailable)
    async def judge_unavailable(_: Request, error: JudgeUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(error)})

    app.add_middleware(CORSMiddleware, allow_origins=config.cors_origins, allow_methods=["*"], allow_headers=["*"])

    def report_or_404(report_id: str) -> Report:
        report = service.get_report(report_id)
        if report is None:
            raise HTTPException(404, f"No report {report_id}")
        return report

    def admitted(report: Report, override: ValidationOverrideIn | None) -> list[validation.Problem]:
        """The validation gate: a report that breaks its schema is analysed only with an override.
        Returns the problems the override covers (empty when the report is valid)."""
        problems = service.validate(report)
        if not problems:
            return []
        if override is None:
            first = "; ".join(f"{p.path} {p.message}" for p in problems[:3])
            more = f" and {len(problems) - 3} more" if len(problems) > 3 else ""
            raise HTTPException(
                409,
                f"{report.id} has {len(problems)} validation {'problem' if len(problems) == 1 else 'problems'}: "
                f"{first}{more}. Fix the report, or override with a reason.",
            )
        if not service.switch_on("validation_override", report.type):
            raise HTTPException(403, "Overriding validation is switched off: fix the report first.")
        if len(override.reason) < config.override_min_reason:
            raise HTTPException(
                422, f"Say why it's safe to analyse anyway, in at least {config.override_min_reason} characters."
            )
        return problems

    def switched_on(report: Report) -> Report:
        if not service.switch_on("pre_qa", report.type):
            raise HTTPException(403, f"Pre-QA is switched off for {report.type.replace('_', ' ')} reports.")
        return report

    def model_allowed(report_types: list[str], model: str | None) -> str | None:
        chosen = model is not None and model != service.judge.name
        if chosen and not all(service.switch_on("model_choice", t) for t in report_types):
            raise HTTPException(403, f"Choosing the model is switched off here: leave it out for {service.judge.name}.")
        return model

    @app.get("/up", tags=["meta"])
    def up() -> dict:
        return {"status": "ok"}

    @app.get("/info", tags=["meta"])
    def info() -> AppInfo:
        return AppInfo(
            model=service.judge.name,
            models=list(service.judges),
            fallback_model=service.fallback.name if service.fallback else None,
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
            ReportSummary(id=r.id, title=r.title, type=r.type, tags=r.tags, client=r.client, note=r.note, source=source)
            for r, source in service.list_reports()
        ]

    @app.get("/reports/{report_id}", tags=["reports"])
    def get_report(report_id: str) -> ReportDetail:
        report = report_or_404(report_id)
        source = dict((r.id, s) for r, s in service.list_reports())[report_id]
        pages = [ReportPage(number=n, id=s.id, title=s.title, body=s.body) for n, s in enumerate(report.sections, 1)]
        files = service.list_files(report)
        prepared = service.prepared(report)
        inputs = sorted(prepared.available_inputs())
        record = prepared.data()
        return ReportDetail(
            report=report,
            source=source,
            pages=pages,
            inputs=inputs,
            files=files,
            record=record,
            whole_floats=Report.whole_floats(record),
        )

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

    def draft_out(rule: Rule) -> RuleOut:
        return _rule_out(rule, {c.rule_id: c.kind for c in service.pending()}.get(rule.id, "live"))

    @app.get("/reports/{report_id}/validation", tags=["reports"])
    def validate_report(report_id: str) -> ValidationOut:
        """Whether the report keeps to its type's schema. Analyse is refused (409) until it does, unless
        a reviewer overrides with a reason."""
        problems = service.validate(report_or_404(report_id))
        return ValidationOut(
            report_id=report_id,
            valid=not problems,
            problems=problems,
            can_override=service.switch_on("validation_override", service.get_report(report_id).type),
            override_min_reason=config.override_min_reason,
        )

    @app.get("/reports/{report_id}/features", tags=["switches"])
    def features(report_id: str) -> Features:
        """Which switched parts of the app are on for this report."""
        kind = report_or_404(report_id).type
        on = {s.name: switches.applies(s, kind) for s in service.switches()}
        return Features(
            report_id=report_id,
            pre_qa=on["pre_qa"],
            release_override=on["release_override"],
            validation_override=on["validation_override"],
            models=list(service.judges) if on["model_choice"] else [service.judge.name],
        )

    @app.get("/switches", tags=["switches"])
    def list_switches() -> list[switches.Switch]:
        """Every feature switch, as it is now, with who changed it last."""
        return service.switches()

    @app.put("/switches/{name}", tags=["switches"])
    def set_switch(name: str, body: SwitchIn) -> switches.Switch:
        """Turn a switch on or off, for every report or only some report types."""
        try:
            return service.set_switch(name, body.on, body.report_types, body.by)
        except KeyError as error:
            raise HTTPException(404, f"No switch {name}") from error
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/rules", tags=["rules"])
    def list_rules(report_type: str | None = None, view: Literal["live", "draft"] = "live") -> list[RuleOut]:
        """The live rules analysis uses, or the working copy (`view=draft`) with each rule's change,
        deleted rules included."""
        if view == "live":
            return [_rule_out(r) for r in service.rules if report_type is None or report_type in r.applies_to]
        kinds = {c.rule_id: c.kind for c in service.pending()}
        working = service.draft_rules()
        deleted = [r for r in service.rules if kinds.get(r.id) == "deleted"]
        live_order = {r.id: i for i, r in enumerate(service.rules)}
        return [
            _rule_out(r, kinds.get(r.id, "live"))
            for r in sorted(working + deleted, key=lambda r: (live_order.get(r.id, len(live_order)), r.id))
            if report_type is None or report_type in r.applies_to
        ]

    @app.get("/rules/{rule_id}", tags=["rules"])
    def get_rule(rule_id: str, view: Literal["live", "draft"] = "live") -> RuleOut:
        """A live rule, or (`view=draft`) the rule as the working copy has it, with its change."""
        if view == "draft":
            kinds = {c.rule_id: c.kind for c in service.pending()}
            rule = {r.id: r for r in service.draft_rules()}.get(rule_id) or (
                service.rules_by_id.get(rule_id) if kinds.get(rule_id) == "deleted" else None
            )
            if rule is None:
                raise HTTPException(404, f"No rule {rule_id}")
            return _rule_out(rule, kinds.get(rule_id, "live"))
        rule = service.rules_by_id.get(rule_id)
        if rule is None:
            raise HTTPException(404, f"No rule {rule_id}")
        return _rule_out(rule)

    @app.post("/rules", tags=["rules"], status_code=201)
    def create_rule(draft: RuleDraft) -> RuleOut:
        """Write a new rule to the working copy. It is validated like a rule file and goes live with the
        next release."""
        try:
            return draft_out(service.save_rule(draft.to_rule()))
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        except RuleFileError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/rules/compile", tags=["rules"])
    def compile_rule(body: CompileRequest) -> Compiled:
        """Turn a rule written in words into an expression, with the model, and try it on the sample
        reports. Saves nothing: review the expression, then save the rule."""
        try:
            return service.compile_rule(body.to_rule(), model_allowed(body.applies_to, body.model))
        except CompileError as error:
            raise HTTPException(422, f"The rule couldn't be compiled: {error}") from error

    @app.post("/rules/try", tags=["rules"])
    def try_rule(body: TryRule) -> RuleTrial:
        """Run a draft rule against one report without saving it. An LLM rule calls the judge."""
        report = report_or_404(body.report_id)
        return service.try_rule(body.rule.to_rule(), report, model_allowed([report.type], body.model))

    @app.put("/rules/{rule_id}", tags=["rules"])
    def update_rule(rule_id: str, draft: RuleDraft) -> RuleOut:
        """Change one of your own rules in the working copy. Bundled rules are read-only: copy one to a new
        id instead."""
        try:
            return draft_out(service.save_rule(draft.to_rule(), replacing=rule_id))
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
        """Delete one of your own rules from the working copy; it stays live until the next release."""
        try:
            service.delete_rule(rule_id)
        except KeyError as error:
            raise HTTPException(404, f"No rule {rule_id}") from error
        except RuleReadOnly as error:
            raise HTTPException(403, str(error)) from error

    # ---------- Rule releases ----------

    @app.get("/releases", tags=["releases"])
    def list_releases() -> RuleReleases:
        """Every release, newest first, and the edits waiting for the next one."""
        all_ = service.list_releases()
        return RuleReleases(live=all_[0].id, pending=service.pending(), releases=[_release_out(r) for r in all_])

    @app.post("/releases/check", tags=["releases"])
    def check_release() -> releases.GateResult:
        """Run the gate on the working copy without publishing."""
        return service.check_release()

    @app.post("/releases", tags=["releases"])
    def publish(body: RuleReleaseIn, response: Response) -> PublishOut:
        """Publish the working copy: 201 with the release when the gate passes, 200 with the failing
        checks when it doesn't (nothing changes), 409 when there is nothing to release."""
        try:
            release, result = service.publish(body.by, body.note)
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        if release is None:
            return PublishOut(release=None, gate=result)
        response.status_code = 201
        return PublishOut(release=_release_out(release), gate=result)

    @app.post("/releases/{release_id}/rollback", tags=["releases"], status_code=201)
    def roll_back(release_id: int, body: RuleRollbackIn) -> RuleReleaseOut:
        """Make an earlier release's rules live again, recorded as a new release."""
        try:
            return _release_out(service.roll_back(release_id, body.by))
        except KeyError as error:
            raise HTTPException(404, f"No release {release_id}") from error
        except RuleConflict as error:
            raise HTTPException(409, str(error)) from error
        except RuleFileError as error:
            raise HTTPException(422, f"Release {release_id} no longer loads: {error}") from error

    @app.delete("/releases/pending", tags=["releases"], status_code=204)
    def discard() -> None:
        """Throw away every unreleased edit: the working copy becomes the live rules again."""
        service.discard_drafts()

    # ---------- Evaluation ----------

    @app.post("/evaluations/quick", tags=["evaluation"])
    def quick(body: ReportRef) -> QuickResult:
        """Decide every code and text rule, and list the rules that can't run. No model call."""
        report = switched_on(report_or_404(body.report_id))
        admitted(report, body.validation_override)
        findings, checked = service.quick_checked(report)
        return QuickResult(report_id=report.id, findings=sort_findings(findings), checked=checked)

    @app.post("/evaluations/plan", tags=["evaluation"])
    def plan(body: ReportRef) -> Plan:
        """Which LLM rules apply, split into batches. Calls no model."""
        report = switched_on(report_or_404(body.report_id))
        return service.plan(report, model_allowed([report.type], body.model))

    @app.post("/evaluations", tags=["evaluation"])
    def evaluate(body: EvaluateRequest) -> engine.BatchResult:
        """Judge one batch of LLM rules. Identical requests come from the result cache."""
        report = switched_on(report_or_404(body.report_id))
        admitted(report, body.validation_override)
        try:
            return service.evaluate(report, body.rule_ids, model_allowed([report.type], body.model))
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/review", tags=["evaluation"])
    def review(body: ReportRef) -> Review:
        """Every check in one call: quick checks, then the LLM batches in parallel."""
        report = switched_on(report_or_404(body.report_id))
        admitted(report, body.validation_override)
        return service.review(report, model=model_allowed([report.type], body.model))

    @app.post("/review/inline", tags=["evaluation"])
    def review_inline(
        report: Report,
        override_by: Annotated[str | None, Query(min_length=2, max_length=80)] = None,
        override_reason: Annotated[str | None, Query(max_length=1000)] = None,
        model: Annotated[str | None, Query(description="A model from /info's models")] = None,
    ) -> Review:
        """Review a report sent in the body, without storing it. A report that breaks its schema needs
        `override_by` and `override_reason`."""
        override = None
        if override_by is not None or override_reason is not None:
            try:
                override = ValidationOverrideIn(by=override_by or "", reason=override_reason or "")
            except ValidationError as error:
                message = "; ".join(_validation_message(e) for e in error.errors())
                raise HTTPException(422, f"override_by and override_reason: {message}") from error
        switched_on(report)
        admitted(report, override)
        return service.review(report, model=model_allowed([report.type], model))

    # ---------- Runs ----------

    @app.post("/runs", tags=["runs"], status_code=201)
    def save_run(body: SaveRun) -> RunOut:
        """Save a finished run. An identical result to the report's last run adds nothing new."""
        report = switched_on(report_or_404(body.report_id))
        problems = admitted(report, body.validation_override)
        findings = sort_findings(body.findings)
        digest = result_hash(findings)

        def record_override(run: Run) -> None:
            if problems and run.validation_override is None:
                session.add(ValidationOverride(
                    run_id=run.id, by=body.validation_override.by, reason=body.validation_override.reason,
                    problems=[p.model_dump() for p in problems],
                ))  # fmt: skip
                session.flush()
                session.refresh(run)

        with sessions.begin() as session:
            last = session.scalars(
                select(Run).where(Run.report_id == report.id).order_by(Run.created_at.desc()).limit(1)
            ).first()
            checked = body.checked or service.checked(report)
            if last and last.result_hash == digest:
                before = session.get(RunCheck, last.id)
                if last.release is None:  # the same result holds for what was checked this time
                    session.merge(RunCheck(run_id=last.id, report_hash=checked.report, rules_hash=checked.rules))
                    record_override(last)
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
            record_override(run)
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
                         "override_reason", "released_by", "released_at", "validation_override_by",
                         "validation_override_reason"])  # fmt: skip
        with sessions() as session:
            for run in session.scalars(select(Run).order_by(Run.created_at)):
                marks = {fb.rule_id: fb.mark for fb in run.feedback}
                overrides = {o.rule_id: o for o in run.overrides}
                released = [run.release.by, run.release.released_at.isoformat()] if run.release else ["", ""]
                v = run.validation_override
                released += [v.by, v.reason] if v else ["", ""]
                for f in run.findings:
                    writer.writerow(map(_cell, [run.id, run.created_at.isoformat(), run.report_id, run.model,
                                                f["rule_id"],
                                     f["severity"], f["status"], f.get("decided_by") or "", f.get("page") or "",
                                     f["message"], f.get("reason", ""), f.get("evidence", ""),
                                     marks.get(f["rule_id"], ""),
                                     getattr(overrides.get(f["rule_id"]), "by", ""),
                                     getattr(overrides.get(f["rule_id"]), "reason", ""), *released]))  # fmt: skip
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
            can_override=service.switch_on("release_override", run_type(run)),
        )

    def run_type(run: Run) -> str | None:
        report = service.get_report(run.report_id)
        return report.type if report else None

    def run_or_404(session, run_id: str) -> Run:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, f"No run {run_id}")
        return run

    def may_override(run: Run, reason: str) -> None:
        if not service.switch_on("release_override", run_type(run)):
            raise HTTPException(403, "Overriding critical findings is switched off: fix the report instead.")
        if len(reason) < config.override_min_reason:
            raise HTTPException(
                422, f"Say why it's safe to release anyway, in at least {config.override_min_reason} characters."
            )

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
            may_override(run, body.reason)
            if any(o.rule_id == body.rule_id for o in run.overrides):
                raise HTTPException(409, f"{body.rule_id} is already overridden on this run.")
            session.add(Override(run_id=run.id, rule_id=body.rule_id, by=body.by, reason=body.reason))
            committed(session, f"{body.rule_id} is already overridden on this run.")
            session.refresh(run)
            return gate_out(session, run)

    @app.post("/runs/{run_id}/overrides/all", tags=["gate"], status_code=201)
    def override_all(run_id: str, body: OverrideAllIn) -> GateOut:
        """Override every blocking finding still open, with one name and reason. Each is recorded as its own
        override, the same as overriding them one by one, so any of them can be withdrawn alone."""
        with sessions.begin() as session:
            run = run_or_404(session, run_id)
            refuse_if_closed(session, run)
            may_override(run, body.reason)
            done = {o.rule_id for o in run.overrides}
            open_ids = [f["rule_id"] for f in gate.blockers(run.findings, config.gate_blocks_not_run)
                        if f["rule_id"] not in done]  # fmt: skip
            if not open_ids:
                raise HTTPException(
                    422, "Every blocking finding is already overridden, so there's nothing to override."
                )
            if set(body.rule_ids) != set(open_ids):
                raise HTTPException(409, "The open findings changed since you looked: look again and retry.")
            session.add_all(Override(run_id=run.id, rule_id=r, by=body.by, reason=body.reason) for r in open_ids)
            committed(session, "Someone overrode one of these at the same moment: look again and retry.")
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
