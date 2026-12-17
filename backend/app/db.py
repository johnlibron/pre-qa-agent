"""Storage: edited and uploaded reports, saved runs, reviewer feedback and the result cache."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _id() -> str:
    return str(uuid.uuid4())


class StoredReport(Base):
    """A report uploaded through the API, or a sample someone edited. Samples on disk stay untouched."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    created_at: Mapped[datetime] = mapped_column(default=_now, index=True)
    report_id: Mapped[str] = mapped_column(String(40), index=True)
    report_title: Mapped[str] = mapped_column(String(200))
    model: Mapped[str] = mapped_column(String(60))
    result_hash: Mapped[str] = mapped_column(String(64), index=True)
    flagged_critical: Mapped[int]
    flagged_warning: Mapped[int]
    passed: Mapped[int]
    not_run: Mapped[int]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(default=0)
    duration_ms: Mapped[int] = mapped_column(default=0)
    findings: Mapped[list] = mapped_column(JSON)

    feedback: Mapped[list["Feedback"]] = relationship(
        back_populates="run", order_by="Feedback.created_at", lazy="selectin"
    )
    overrides: Mapped[list["Override"]] = relationship(
        back_populates="run", order_by="Override.created_at", lazy="selectin"
    )
    release: Mapped["Release | None"] = relationship(back_populates="run", lazy="selectin")
    validation_override: Mapped["ValidationOverride | None"] = relationship(back_populates="run", lazy="selectin")


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(default=_now)
    mark: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500))

    run: Mapped[Run] = relationship(back_populates="feedback")


class RunCheck(Base):
    """What a run's findings were worked out from, as hashes, so the gate can tell if it changed since:
    the report as the checks saw it (its files' text and photos included) and the rules for its type."""

    __tablename__ = "run_checks"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    report_hash: Mapped[str] = mapped_column(String(64))
    rules_hash: Mapped[str] = mapped_column(String(64))


class Override(Base):
    """A reviewer's decision to release a report despite one blocking finding, with the reason."""

    __tablename__ = "overrides"
    __table_args__ = (UniqueConstraint("run_id", "rule_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    rule_id: Mapped[str] = mapped_column(String(20))
    by: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(default=_now)

    run: Mapped[Run] = relationship(back_populates="overrides")


class Release(Base):
    """The run a report was released on: once written, the run's gate is closed for good."""

    __tablename__ = "releases"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    by: Mapped[str] = mapped_column(String(80))
    released_at: Mapped[datetime] = mapped_column(default=_now)

    run: Mapped[Run] = relationship(back_populates="release")


class ValidationOverride(Base):
    """A run analysed although its report broke its schema: who allowed it, why, and the problems."""

    __tablename__ = "validation_overrides"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    by: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(1000))
    problems: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    run: Mapped[Run] = relationship(back_populates="validation_override")


class SwitchState(Base):
    """A feature switch someone has set; switches nobody has set take their default from the settings."""

    __tablename__ = "switches"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    on: Mapped[bool]
    report_types: Mapped[list | None] = mapped_column(JSON, nullable=True)
    changed_by: Mapped[str] = mapped_column(String(80))
    changed_at: Mapped[datetime] = mapped_column(default=_now)


class RuleRelease(Base):
    """A published set of custom rules: a snapshot of every rule file, and the gate it passed."""

    __tablename__ = "rule_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    by: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(500), default="")
    kind: Mapped[str] = mapped_column(String(10))  # initial | publish | rollback
    files: Mapped[dict] = mapped_column(JSON)  # relative path -> rule file text
    changes: Mapped[list] = mapped_column(JSON, default=list)
    gate: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class CachedResult(Base):
    """Identical requests (same report, same rules, same model) are answered without a model call."""

    __tablename__ = "result_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    payload: Mapped[dict] = mapped_column(JSON)


class StoredFile(Base):
    """A document or photo uploaded for a report. The bytes live in FILES_DIR under the file's id."""

    __tablename__ = "files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    report_id: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # document | photo
    attachment: Mapped[str | None] = mapped_column(String(60))
    caption: Mapped[str] = mapped_column(String(200), default="")
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(60))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=_now)


class CachedExtraction(Base):
    """What was read from a file, by content hash, so a file is OCR'd once."""

    __tablename__ = "extractions"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    payload: Mapped[dict] = mapped_column(JSON)


def make_sessionmaker(database_url: str) -> sessionmaker:
    if database_url.startswith("sqlite:///"):
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
