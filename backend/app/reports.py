"""Reports: any document a team writes and a reviewer checks before it goes out.

A report has three parts the checks can read:

* ``fields``: structured data, any JSON (amounts, dates, line items, ratings...). Code rules read it.
* ``sections``: the written report, in order. Each section is one page of the preview, and the
  model reads them as a reviewer would.
* ``attachments``: supporting documents as text (receipts, statements...). A rule that ``requires``
  an attachment the report doesn't carry is listed as "could not run", never dropped.
* ``photos``: photographs, each with a caption and the date stamp read from it by OCR.

Attachments can also arrive as files (scans, PDFs, photos): uploaded through the API, or listed in
a sample's ``files``. ``app.documents`` reads them (PDF text layer, or Tesseract OCR) and the text
becomes the attachment's text; photos become ``photos`` entries. See ``PreQaService.prepared``.

Expressions see the report as ``{"type", "tags", "client", "fields", "sections": {id: body}, "text",
"attachments", "photos"}``, so ``$.fields.total``, ``$.sections.summary``, ``$.text`` (every section's
text, in order, for a question whose answer could be anywhere) or ``$.photos``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


CLIENT_PATTERN = r"^[a-z0-9][a-z0-9-]*$"  # lower case and hyphens; a rule's clients take the same form


class Section(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str
    body: str = ""


class FileRef(BaseModel):
    """A file that ships with a sample report, relative to the samples folder: a document or a photo."""

    path: str = Field(pattern=r"^[A-Za-z0-9_\-/. ]+$")
    attachment: str | None = Field(None, description="The attachment this document provides.")
    photo: str | None = Field(None, description="The caption, when the file is a photo.")

    @model_validator(mode="after")
    def _one_kind(self) -> FileRef:
        if (self.attachment is None) == (self.photo is None):
            raise ValueError("a file is either an attachment (give its name) or a photo (give a caption)")
        if ".." in self.path.split("/"):
            raise ValueError("a file path can't leave the samples folder")
        return self


class Photo(BaseModel):
    id: str
    caption: str = ""
    date_stamp: str | None = Field(None, description="The date burned into the photo, as read by OCR.")
    stamp_text: str = ""


class Report(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    title: str
    type: str
    tags: list[str] = Field(default_factory=list)
    client: str | None = Field(
        None,
        pattern=CLIENT_PATTERN,
        description="Who the report is for; rules may apply only to some clients.",
    )
    note: str = Field("", description="What this sample demonstrates. Not part of the report.")
    fields: dict[str, Any] = Field(default_factory=dict)
    sections: list[Section]
    attachments: dict[str, str] = Field(default_factory=dict)
    photos: list[Photo] = Field(default_factory=list)
    files: list[FileRef] = Field(default_factory=list)

    @staticmethod
    def whole_floats(value: Any, path: tuple = ()) -> list[list]:
        """The path to every float in ``value`` that is a whole number: JSON writes 10.0, but JavaScript
        reads 10, and the browser's copy of the code checks needs to know it was a float."""
        if isinstance(value, float) and value.is_integer():
            return [list(path)]
        if isinstance(value, dict):
            return [p for k, v in value.items() for p in Report.whole_floats(v, (*path, k))]
        if isinstance(value, list):
            return [p for i, v in enumerate(value) for p in Report.whole_floats(v, (*path, i))]
        return []

    def available_inputs(self) -> set[str]:
        inputs = {"report", *(name for name, text in self.attachments.items() if text.strip())}
        # Photos count as an input once a date stamp has been read from one: without OCR they can't be checked.
        return inputs | {"photos"} if any(photo.date_stamp for photo in self.photos) else inputs

    def data(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "tags": self.tags,
            "client": self.client,
            "fields": self.fields,
            "sections": {s.id: s.body for s in self.sections},
            "text": "\n\n".join(s.body.strip() for s in self.sections if s.body.strip()),
            "attachments": self.attachments,
            "photos": [photo.model_dump() for photo in self.photos],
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

    def contains_quote(self, quote: str) -> bool:
        """Whether a quote appears in the report, its data or its attachments. Whitespace, case and
        curly quotes are ignored, and a quote joined with an ellipsis must match piece by piece."""
        # a separator no quote contains, so a quote can't run from one value into the next
        haystack = _normal(" \u241e ".join([self.text(), *_strings(self.fields), *self.attachments.values()]))
        pieces = [_normal(p) for p in re.split(r"\.\.\.|…", quote)]
        pieces = [p for p in pieces if p]
        return bool(pieces) and all(p in haystack for p in pieces)

    def page_of_section(self, section_id: str | None) -> int | None:
        for n, section in enumerate(self.sections, start=1):
            if section.id == section_id:
                return n
        return None


_SMART = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _strings(value) -> list[str]:
    """Every value in the report's data as plain text, so a quote of it matches as written."""
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [] if value is None else [str(value)]


def _normal(text: str) -> str:
    return " ".join(text.translate(_SMART).split()).lower().strip(" .,;:\"'")


def load_samples(directory: Path = SAMPLES_DIR) -> dict[str, Report]:
    reports = [Report(**json.loads(path.read_text())) for path in sorted(directory.glob("*.json"))]
    return {report.id: report for report in reports}
