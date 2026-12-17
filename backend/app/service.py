"""The application service: reports, rules and the judge wired together, for the API and the CLI."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select as sql_select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app import classifier, compiler, documents, engine, gate, releases, switches, validation
from app import judge as judges
from app.config import Settings
from app.db import CachedExtraction, CachedResult, RuleRelease, StoredFile, StoredReport, SwitchState
from app.judge import (
    PRICES,
    ClaudeJudge,
    FallbackJudge,
    GeminiJudge,
    JudgementModel,
    MissingKey,
    OfflineJudge,
    OllamaJudge,
    UnavailableJudge,
)
from app.reports import Photo, Report, load_samples
from app.rules import Bucket, Rule, RuleFileError, file_name, load_rules, parse_rule_file, to_markdown


def model_choices(settings: Settings) -> list[str]:
    """PREQA_MODEL first (the default), then each other model in PREQA_MODELS, once."""
    extra = [m.strip() for m in settings.preqa_models.split(",") if m.strip()]
    return list(dict.fromkeys([settings.preqa_model, *extra]))


def make_judge(settings: Settings, spec: str | None = None) -> JudgementModel:
    if spec is not None:
        settings = settings.model_copy(update={"preqa_model": spec})
    if settings.preqa_model == "offline":
        return OfflineJudge(delay_seconds=settings.offline_delay_seconds)
    if settings.preqa_model.startswith("ollama:"):
        model = settings.preqa_model.removeprefix("ollama:")
        if not model:
            raise ValueError("PREQA_MODEL=ollama: needs a model name, e.g. ollama:qwen2.5:7b")
        return OllamaJudge(model, settings.ollama_url, settings.ollama_num_ctx, settings.ollama_timeout_seconds)
    if settings.preqa_model.startswith("gemini:"):
        judges.GEMINI_PRICES.update({"in": settings.gemini_price_in, "out": settings.gemini_price_out})
        return GeminiJudge(settings.preqa_model.removeprefix("gemini:"), settings.gemini_api_key)
    if settings.preqa_model not in PRICES:
        raise ValueError(
            f"PREQA_MODEL={settings.preqa_model!r} has no price row; "
            f"choose one of {sorted(PRICES)}, ollama:<model> or gemini:<model>"
        )
    return ClaudeJudge(settings.preqa_model, effort=settings.preqa_effort)


class Plan(BaseModel):
    report_id: str
    model: str
    batches: list[list[str]]
    llm_rules: int
    # a could-not-run card per planned rule, for a batch the model doesn't answer
    waiting: list[engine.Finding] = []


class FileInfo(BaseModel):
    """A document or photo attached to a report, and what was read from it."""

    id: str
    report_id: str
    source: str  # "sample" or "uploaded"
    kind: str  # "document" or "photo"
    attachment: str | None = None
    caption: str = ""
    filename: str
    content_type: str
    size: int
    method: str = ""
    pages: int = 0
    ocr_pages: int = 0
    text: str = ""
    date_stamp: str | None = None
    stamp_text: str = ""
    notes: list[str] = []


class FileError(ValueError):
    pass


class RuleTrial(BaseModel):
    """What a draft rule says about one report, before it is saved."""

    report_id: str
    applies: bool
    finding: engine.Finding | None = None
    model: str
    cost_usd: float = 0


class RuleConflict(ValueError):
    pass


class UnknownModel(ValueError):
    pass


class RuleReadOnly(PermissionError):
    pass


class Review(BaseModel):
    """Every finding for one report, from all three kinds of check."""

    report_id: str
    model: str
    fallback: str | None = None  # why the fallback model answered some batches, when it did
    findings: list[engine.Finding]
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    duration_ms: int = 0


def result_hash(findings: list[engine.Finding]) -> str:
    # an unanswered card blocks where a plain could-not-run may not, so it is a different result;
    # only flagged ones carry the mark, so hashes of runs saved before it stay the same
    key = sorted((f.rule_id, f.status, True) if f.unanswered else (f.rule_id, f.status) for f in findings)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


class PreQaService:
    def __init__(self, settings: Settings, sessions: sessionmaker, judge: JudgementModel | None = None) -> None:
        self.settings = settings
        self.sessions = sessions
        self._rules_lock = threading.RLock()
        self._files_lock = threading.Lock()
        releases.recover(settings.custom_rules_dir)
        releases.recover(self.drafts_dir)
        self._load_rules()
        self.samples: dict[str, Report] = load_samples(settings.samples_dir)
        self.schemas = validation.load_schemas(settings.schemas_dir)
        try:
            self.judge = judge or make_judge(settings)
        except MissingKey as error:
            if not settings.preqa_fallback_model.strip():
                raise
            self.judge = UnavailableJudge(settings.preqa_model, str(error))  # its fallback answers
        self.judges: dict[str, JudgementModel] = {self.judge.name: self.judge}
        for spec in model_choices(settings)[1:]:
            try:
                extra = make_judge(settings, spec)
            except MissingKey as error:  # one optional model without its key mustn't stop the rest
                extra = UnavailableJudge(spec, str(error))
            self.judges.setdefault(extra.name, extra)
        self.fallback = self._with_fallback(settings)
        self.classifier = classifier.make_classifier(settings.classifier, settings.classifier_model_dir)
        self._start_releases()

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

    # ---------- Files: documents and photos ----------

    def _sample_files(self, report: Report) -> list[tuple[str, Path, dict]]:
        """(id, path, meta) for each file a sample lists, only when it sits inside the samples folder."""
        root = self.settings.samples_dir.resolve()
        out = []
        for index, ref in enumerate(report.files):
            path = (root / ref.path).resolve()
            if root in path.parents and path.is_file():
                meta = {"kind": "photo" if ref.photo is not None else "document",
                        "attachment": ref.attachment, "caption": ref.photo or ""}  # fmt: skip
                out.append((f"sample-{index}", path, meta))
        return out

    def _read(self, data: bytes, filename: str, kind: str) -> documents.Extraction:
        digest = hashlib.sha256(data).hexdigest()
        ocr = documents.tesseract_version() is not None
        key = f"{kind}:{documents.EXTRACTOR_VERSION}:{int(ocr)}:{digest}"
        with self.sessions() as session:
            hit = session.get(CachedExtraction, key)
            if hit:
                return documents.Extraction(**hit.payload)
        with self._files_lock:
            read = documents.read_photo if kind == "photo" else lambda d: documents.extract_document(d, filename)
            result = read(data)
            with self.sessions.begin() as session:
                if not session.get(CachedExtraction, key):
                    session.add(CachedExtraction(key=key, payload=result.__dict__))
        return result

    def _info(self, file_id, report_id, source, meta, filename, content_type, data) -> FileInfo:
        read = self._read(data, filename, meta["kind"])
        return FileInfo(
            id=file_id, report_id=report_id, source=source, kind=meta["kind"], attachment=meta.get("attachment"),
            caption=meta.get("caption", ""), filename=filename, content_type=content_type, size=len(data),
            method=read.method, pages=read.pages, ocr_pages=read.ocr_pages, text=read.text,
            date_stamp=read.date_stamp, stamp_text=read.stamp_text, notes=read.notes,
        )  # fmt: skip

    def list_files(self, report: Report) -> list[FileInfo]:
        infos = []
        for file_id, path, meta in self._sample_files(report):
            content_type = documents.DOCUMENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
            infos.append(self._info(file_id, report.id, "sample", meta, path.name, content_type, path.read_bytes()))
        with self.sessions() as session:
            rows = session.scalars(
                sql_select(StoredFile).where(StoredFile.report_id == report.id).order_by(StoredFile.created_at)
            ).all()
        for row in rows:
            path = self.settings.files_dir / row.id
            if path.is_file():
                meta = {"kind": row.kind, "attachment": row.attachment, "caption": row.caption}
                infos.append(self._info(row.id, report.id, "uploaded", meta, row.filename, row.content_type,
                                        path.read_bytes()))  # fmt: skip
        return infos

    def file_content(self, report: Report, file_id: str) -> tuple[bytes, str, str] | None:
        for sample_id, path, _ in self._sample_files(report):
            if sample_id == file_id:
                return (
                    path.read_bytes(),
                    documents.DOCUMENT_TYPES.get(path.suffix.lower(), "application/octet-stream"),
                    path.name,
                )
        with self.sessions() as session:
            row = session.get(StoredFile, file_id)
            if row is None or row.report_id != report.id:
                return None
            return (self.settings.files_dir / row.id).read_bytes(), row.content_type, row.filename

    def add_file(self, report: Report, data: bytes, filename: str, kind: str, attachment: str | None,
                 caption: str) -> FileInfo:  # fmt: skip
        suffix = Path(filename).suffix.lower()
        allowed = documents.IMAGE_TYPES if kind == "photo" else documents.DOCUMENT_TYPES
        if kind not in ("document", "photo"):
            raise FileError("kind must be document or photo")
        if suffix not in allowed:
            raise FileError(f"a {kind} must be one of {', '.join(sorted(allowed))}")
        if not data:
            raise FileError("the file is empty")
        if len(data) > self.settings.max_upload_mb * 1024 * 1024:
            raise FileError(f"the file is larger than {self.settings.max_upload_mb} MB")
        if kind == "document" and not (attachment and re.fullmatch(r"[a-z0-9_]{1,60}", attachment)):
            raise FileError("a document needs an attachment name: lower-case letters, digits and underscores")
        row = StoredFile(report_id=report.id, kind=kind, attachment=attachment if kind == "document" else None,
                         caption=caption[:200], filename=Path(filename).name[:200], content_type=allowed[suffix],
                         size=len(data), sha256=hashlib.sha256(data).hexdigest())  # fmt: skip
        with self.sessions.begin() as session:
            session.add(row)
            session.flush()
            file_id = row.id
        self.settings.files_dir.mkdir(parents=True, exist_ok=True)
        (self.settings.files_dir / file_id).write_bytes(data)
        meta = {"kind": kind, "attachment": row.attachment, "caption": row.caption}
        return self._info(file_id, report.id, "uploaded", meta, row.filename, row.content_type, data)

    def delete_file(self, report: Report, file_id: str) -> bool:
        with self.sessions.begin() as session:
            row = session.get(StoredFile, file_id)
            if row is None or row.report_id != report.id:
                return False
            session.delete(row)
        (self.settings.files_dir / file_id).unlink(missing_ok=True)
        return True

    def prepared(self, report: Report) -> Report:
        """The report as the checks see it: text read from its files becomes attachment text, and its
        photos are listed with the date stamps read from them. When a file couldn't be read in full
        (a scanned page and no Tesseract), a typed transcription the report already has is kept."""
        files = self.list_files(report)
        if not files:
            return report
        attachments = dict(report.attachments)
        read: dict[str, list[str]] = {}
        photos = list(report.photos)
        for info in files:
            if info.kind == "photo":
                photos.append(Photo(id=info.id, caption=info.caption or info.filename, date_stamp=info.date_stamp,
                                    stamp_text=info.stamp_text))  # fmt: skip
            elif info.attachment:
                read.setdefault(info.attachment, []).append(info)
        for name, infos in read.items():
            whole = all(i.text and not i.notes for i in infos)
            if whole or not attachments.get(name, "").strip():
                attachments[name] = "\n\n".join(i.text for i in infos if i.text)
        return report.model_copy(update={"attachments": attachments, "photos": photos})

    def checked(self, report: Report) -> gate.Checked:
        return gate.checked(self.prepared(report), self.rules)

    def warm(self) -> None:
        """Read every sample's files once, so the first Analyse doesn't wait for OCR."""
        for report in self.samples.values():
            self.list_files(report)

    def validate(self, report: Report) -> list[validation.Problem]:
        """How the report breaks its type's schema; empty when it keeps to it or its type has none."""
        return validation.validate(report, self.schemas.get(report.type))

    # ---------- Rules ----------

    def _load_rules(self) -> None:
        self.rules: list[Rule] = load_rules(self.settings.rules_dir, self.settings.custom_rules_dir)
        self.rules_by_id = {r.id: r for r in self.rules}

    # ---------- Feature switches ----------

    def switches(self) -> list[switches.Switch]:
        with self.sessions() as session:
            stored = {row.name: row for row in session.scalars(sql_select(SwitchState))}
        out = []
        for d in switches.definitions(self.settings).values():
            row = stored.get(d.name)
            out.append(
                switches.Switch(
                    name=d.name, title=d.title, description=d.description, default=d.default,
                    on=row.on if row else d.default, report_types=row.report_types if row else None,
                    changed_by=row.changed_by if row else None, changed_at=row.changed_at if row else None,
                )
            )  # fmt: skip
        return out

    def switch_on(self, name: str, report_type: str | None = None) -> bool:
        return switches.applies(next(s for s in self.switches() if s.name == name), report_type)

    def report_types(self) -> set[str]:
        """Every report type the app knows: those the rules apply to and those of the reports it holds."""
        return {t for r in self.rules for t in r.applies_to} | {r.type for r, _ in self.list_reports()}

    def set_switch(self, name: str, on: bool, report_types: list[str] | None, by: str) -> switches.Switch:
        if name not in switches.definitions(self.settings):
            raise KeyError(name)
        stored = next(s for s in self.switches() if s.name == name).report_types or []
        # A type already on the switch may stay after its last report goes; a new one must exist, as a
        # typo would quietly switch the feature off for every report.
        unknown = sorted(set(report_types or []) - self.report_types() - set(stored))
        if unknown:
            raise ValueError(
                f"No reports of type {', '.join(unknown)}; choose from {', '.join(sorted(self.report_types()))}"
            )
        try:
            with self.sessions.begin() as session:
                session.merge(SwitchState(name=name, on=on, report_types=report_types, changed_by=by,
                                          changed_at=datetime.now(UTC)))  # fmt: skip
        except IntegrityError as error:  # two first-ever changes to the same switch at once
            raise RuleConflict(
                f"{name} was changed at the same moment by someone else: look again and retry"
            ) from error
        return next(s for s in self.switches() if s.name == name)

    def _with_fallback(self, settings: Settings) -> JudgementModel | None:
        """Wrap every model but the offline stand-in and the fallback itself with PREQA_FALLBACK_MODEL."""
        spec = settings.preqa_fallback_model.strip()
        if not spec:
            return None
        if spec == self.judge.name:
            raise ValueError(f"PREQA_FALLBACK_MODEL={spec} is PREQA_MODEL itself: name a different model, or none")
        try:
            fallback = self.judges.get(spec) or make_judge(settings, spec)
        except MissingKey as error:
            fallback = UnavailableJudge(spec, str(error))
        rest = settings.preqa_fallback_minutes * 60
        for name, judge in list(self.judges.items()):
            if name not in ("offline", fallback.name):
                self.judges[name] = FallbackJudge(judge, fallback, rest)
        self.judge = self.judges[self.judge.name]
        return fallback

    def judge_for(self, model: str | None) -> JudgementModel:
        """The judge a request asked for, by name; the default when it asked for none."""
        if model is None:
            return self.judge
        if model not in self.judges:
            raise UnknownModel(f"{model} isn't offered here; choose one of {', '.join(self.judges)}")
        return self.judges[model]

    # ---------- Rule releases ----------

    @property
    def drafts_dir(self) -> Path:
        live = self.settings.custom_rules_dir
        return self.settings.rule_drafts_dir or live.with_name(f"{live.name}-drafts")

    def _start_releases(self) -> None:
        """The working copy starts as the live rules, and the live rules as found become release 1."""
        live = releases.snapshot(self.settings.custom_rules_dir)
        if not self.drafts_dir.exists():
            releases.write_snapshot(self.drafts_dir, live)
        with self.sessions.begin() as session:
            if session.scalars(sql_select(RuleRelease).limit(1)).first() is None:
                session.add(
                    RuleRelease(by="start-up", kind="initial", files=live, note="The rules as found at start-up")
                )

    def draft_rules(self) -> list[Rule]:
        """Bundled rules plus the working copy: what the next release would make live."""
        with self._rules_lock:  # a publish, rollback or discard swaps the folder out from under a reader
            return load_rules(self.settings.rules_dir, self.drafts_dir)

    def pending(self) -> list[releases.Change]:
        with self._rules_lock:
            return releases.changes(self.rules, self.draft_rules())

    def check_release(self) -> releases.GateResult:
        reports = [self.prepared(r) for r, _ in self.list_reports()]
        with self._rules_lock:
            result, _ = releases.run_gate(
                self.settings.rules_dir, self.drafts_dir, self.rules, reports, self.classifier
            )
        return result

    def publish(self, by: str, note: str) -> tuple[RuleRelease | None, releases.GateResult]:
        """Run the gate on the working copy; when it passes, make it live and record the release."""
        with self._rules_lock:
            pending = self.pending()
            if not pending:
                raise RuleConflict("Nothing to release: the working copy matches the live rules.")
            result = self.check_release()
            if not result.passed:
                return None, result
            files = releases.snapshot(self.drafts_dir)
            releases.write_snapshot(self.settings.custom_rules_dir, files)
            self._load_rules()
            with self.sessions.begin() as session:
                release = RuleRelease(by=by, note=note, kind="publish", files=files,
                                      changes=[c.model_dump() for c in pending], gate=result.model_dump())  # fmt: skip
                session.add(release)
            return release, result

    def roll_back(self, release_id: int, by: str) -> RuleRelease:
        """Make an earlier release's rules live again, as a new release. Needs no pending edits."""
        with self._rules_lock:
            if self.pending():
                raise RuleConflict("There are unreleased changes: publish or discard them first.")
            with self.sessions() as session:
                target = session.get(RuleRelease, release_id)
            if target is None:
                raise KeyError(release_id)
            with tempfile.TemporaryDirectory() as tmp:  # it must still load with today's bundled rules
                releases.write_snapshot(Path(tmp) / "rules", target.files)
                load_rules(self.settings.rules_dir, Path(tmp) / "rules")
            back = [c.model_dump() for c in releases.changes(self.rules, self._rules_from(target.files))]
            if not back:
                raise RuleConflict(f"Release {release_id} has the same rules as the live ones: they are already live.")
            releases.write_snapshot(self.settings.custom_rules_dir, target.files)
            releases.write_snapshot(self.drafts_dir, target.files)
            self._load_rules()
            with self.sessions.begin() as session:
                release = RuleRelease(by=by, kind="rollback", files=target.files, changes=back,
                                      note=f"Rolled back to release {release_id}")  # fmt: skip
                session.add(release)
            return release

    def _rules_from(self, files: dict[str, str]) -> list[Rule]:
        with tempfile.TemporaryDirectory() as tmp:
            releases.write_snapshot(Path(tmp) / "rules", files)
            return load_rules(self.settings.rules_dir, Path(tmp) / "rules")

    def discard_drafts(self) -> None:
        with self._rules_lock:
            releases.write_snapshot(self.drafts_dir, releases.snapshot(self.settings.custom_rules_dir))

    def list_releases(self) -> list[RuleRelease]:
        with self.sessions() as session:
            return list(session.scalars(sql_select(RuleRelease).order_by(RuleRelease.id.desc())))

    def save_rule(self, draft: Rule, replacing: str | None = None) -> Rule:
        """Write a rule file to the working copy. It goes live with the next release. Bundled rules
        are read-only."""
        with self._rules_lock:
            working = {r.id: r for r in self.draft_rules()}
            if replacing is not None:
                old = working.get(replacing)
                if old is None:
                    raise KeyError(replacing)
                if old.source != "custom":
                    raise RuleReadOnly(f"{replacing} is a bundled rule; copy it to a new id to change it")
            else:
                old = None
            if draft.id in working and draft.id != replacing:
                raise RuleConflict(f"There is already a rule {draft.id}")

            rule = draft.model_copy(update={"source": "custom", "pack": draft.pack or "custom"})
            path = self.drafts_dir / rule.pack / file_name(rule)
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
                old_path = self.drafts_dir / old.pack / old.file
                if old_path != path:
                    old_path.unlink(missing_ok=True)
            tmp.replace(path)
            return {r.id: r for r in self.draft_rules()}[rule.id]

    def delete_rule(self, rule_id: str) -> None:
        with self._rules_lock:
            rule = {r.id: r for r in self.draft_rules()}.get(rule_id)
            if rule is None:
                raise KeyError(rule_id)
            if rule.source != "custom":
                raise RuleReadOnly(f"{rule_id} is a bundled rule and can't be deleted here")
            (self.drafts_dir / rule.pack / rule.file).unlink(missing_ok=True)

    def compile_rule(self, draft: Rule, model: str | None = None) -> compiler.Compiled:
        """The model's expression for a rule written in words, tried on every report of its type."""
        judge = self.judge_for(model)
        reports = [self.prepared(r) for r, _ in self.list_reports()]
        bundled = [r for r in self.rules if r.source == "bundled"]
        return compiler.compile_rule(draft, judge, reports, bundled, self.classifier)

    def try_rule(self, draft: Rule, report: Report, model: str | None = None) -> RuleTrial:
        """Run a draft rule against one report, as Analyse would, without saving anything."""
        judge = self.judge_for(model)
        rule = draft.model_copy(update={"disabled": False, "pack": draft.pack or "custom"})
        report = self.prepared(report)
        base = {"report_id": report.id, "model": judge.name}
        if not rule.applies(report.type, report.tags, report.client):
            return RuleTrial(**base, applies=False)
        runnable, not_run = engine.select([rule], report)
        if not_run:
            return RuleTrial(**base, applies=True, finding=not_run[0])
        if rule.bucket != Bucket.LLM:
            return RuleTrial(**base, applies=True, finding=engine.quick_checks(report, runnable, self.classifier)[0])
        judged = engine.judge_batch(report, runnable, judge)
        return RuleTrial(
            **{**base, "model": judged.model},
            applies=True,
            finding=judged.findings[0],
            cost_usd=round(judged.cost_usd, 6),
        )

    # ---------- Evaluation ----------

    def quick(self, report: Report) -> list[engine.Finding]:
        """Code and text rules, plus every rule that can't run. No model call."""
        return self._quick(self.prepared(report))

    def quick_checked(self, report: Report) -> tuple[list[engine.Finding], gate.Checked]:
        """The quick findings and what they were worked out from, read from the report once."""
        prepared = self.prepared(report)
        checked = gate.checked(prepared, self.rules)
        return self._quick(prepared), checked

    def plan(self, report: Report, model: str | None = None) -> Plan:
        return self._plan(self.prepared(report), self.judge_for(model))

    def evaluate(self, report: Report, rule_ids: list[str], model: str | None = None) -> engine.BatchResult:
        return self._evaluate(self.prepared(report), rule_ids, self.judge_for(model))

    def _quick(self, report: Report) -> list[engine.Finding]:
        runnable, not_run = engine.select(self.rules, report)
        return engine.quick_checks(report, runnable, self.classifier) + not_run

    def _plan(self, report: Report, judge: JudgementModel) -> Plan:
        runnable, _ = engine.select(self.rules, report)
        batches = engine.plan_batches(runnable, self.settings.batch_max_rules, self.settings.batch_max_chars)
        by_id = {rule.id: rule for rule in runnable}
        waiting = [
            engine.not_answered(by_id[rid], report, "The model didn't answer this rule.")
            for batch in batches
            for rid in batch
        ]
        return Plan(
            report_id=report.id, model=judge.name, batches=batches, llm_rules=sum(map(len, batches)), waiting=waiting
        )

    def _evaluate(self, report: Report, rule_ids: list[str], judge: JudgementModel) -> engine.BatchResult:
        runnable, _ = engine.select(self.rules, report)
        allowed = {r.id: r for r in runnable if r.bucket == "llm"}
        unknown = [rid for rid in rule_ids if rid not in allowed]
        if unknown:
            raise ValueError(f"not LLM rules that apply to this report: {', '.join(unknown)}")
        rules = [allowed[rid] for rid in rule_ids]

        key = engine.request_key(report, rules, judge.name)
        keys = [key]
        if isinstance(judge, FallbackJudge) and judge.resting():  # the fallback would answer: reuse its result
            keys.append(engine.request_key(report, rules, judge.fallback.name))
        with self.sessions() as session:
            for k in keys:
                if hit := session.get(CachedResult, k):
                    payload = {**hit.payload, "cached": True, "cost_usd": 0}
                    if k == key:  # asked of the model that answered: no stand-in this time
                        payload["fallback"] = None
                    else:  # the fallback stands in again: say why now, not why when it was cached
                        payload["fallback"] = judge.reason
                    return engine.BatchResult(**payload)

        judged = engine.judge_batch(report, rules, judge)
        usage = judged.usage
        result = engine.BatchResult(
            findings=judged.findings,
            model=judged.model,
            fallback=judged.fallback or None,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cost_usd=round(judged.cost_usd, 6),
        )
        if judged.fallback:  # cached as the model that answered, never as the one asked
            key = engine.request_key(report, rules, judged.model)
        if not judged.mixed and not any(f.status == "not_run" for f in judged.findings):
            with self.sessions.begin() as session:
                if not session.get(CachedResult, key):
                    session.add(CachedResult(key=key, payload=result.model_dump(mode="json")))
        return result

    def review(self, report: Report, parallel: int = 3, model: str | None = None) -> Review:
        """The whole pipeline in one call, for the API's /review and the command line."""
        judge = self.judge_for(model)
        started = time.monotonic()
        report = self.prepared(report)
        findings = self._quick(report)
        plan = self._plan(report, judge)
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            results = list(pool.map(lambda ids: self._evaluate(report, ids, judge), plan.batches))
        for result in results:
            findings += result.findings
        stood_in = next((r for r in results if r.fallback), None)
        return Review(
            report_id=report.id,
            model=stood_in.model if stood_in else judge.name,
            fallback=stood_in.fallback if stood_in else None,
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
