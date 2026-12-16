"""Reports: any document a team writes and a reviewer checks before it goes out.

A report has three parts the checks can read:

* ``fields``: structured data, any JSON (amounts, dates, line items, ratings...). Code rules read it.
* ``sections``: the written report, in order. Each section is one page of the preview, and the
  model reads them as a reviewer would.
* ``attachments``: supporting documents as text (receipts, statements...). A rule that ``requires``
  an attachment the report doesn't carry is listed as "could not run", never dropped.

Expressions see the report as ``{"type", "tags", "fields", "sections": {id: body}, "attachments"}``,
so ``$.fields.total`` or ``$.sections.summary``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


class Section(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str
    body: str = ""


class Report(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    title: str
    type: str
    tags: list[str] = Field(default_factory=list)
    note: str = Field("", description="What this sample demonstrates. Not part of the report.")
    fields: dict[str, Any] = Field(default_factory=dict)
    sections: list[Section]
    attachments: dict[str, str] = Field(default_factory=dict)

    def available_inputs(self) -> set[str]:
        return {"report", *(name for name, text in self.attachments.items() if text.strip())}

    def data(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "tags": self.tags,
            "fields": self.fields,
            "sections": {s.id: s.body for s in self.sections},
            "attachments": self.attachments,
        }

    def text(self) -> str:
        """The written report as a reviewer reads it, one marker per page."""
        return "\n".join(
            f"=== Page {n}: {s.title} ===\n{s.body.strip()}\n" for n, s in enumerate(self.sections, start=1)
        )

    def page_of(self, quote: str) -> int | None:
        needle = " ".join(quote.split()).lower()
        if not needle:
            return None
        for n, section in enumerate(self.sections, start=1):
            if needle in " ".join(section.body.split()).lower():
                return n
        return None

    def page_of_section(self, section_id: str | None) -> int | None:
        for n, section in enumerate(self.sections, start=1):
            if section.id == section_id:
                return n
        return None


def load_samples(directory: Path = SAMPLES_DIR) -> dict[str, Report]:
    reports = [Report(**json.loads(path.read_text())) for path in sorted(directory.glob("*.json"))]
    return {report.id: report for report in reports}
