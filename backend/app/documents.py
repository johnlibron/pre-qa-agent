"""Reading attachments and photos: text from PDFs, scans and photographs, with Tesseract OCR.

* **PDF**: each page's text layer is used when it has one. A page without text (a scan) is
  rendered at 300 dpi and read by Tesseract. At most ``MAX_PAGES`` pages are read, and at most
  ``MAX_OCR_PAGES`` of them by OCR.
* **Image** (PNG, JPEG, TIFF, WebP): read by Tesseract.
* **Text file**: read as it is.
* **Photo**: the burned-in date stamp in the bottom-right corner is read by Tesseract four ways
  (two masks isolating the stamp's colour, then greyscale) and the date most readings agree on
  is kept, as an ISO date.

Tesseract is a system program (``apt install tesseract-ocr``; it is in the API image). Without it,
text layers and text files still work, scans and photos come back with a note saying OCR is
unavailable, and the report keeps any typed transcription it already has.
"""

from __future__ import annotations

import io
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

MAX_PAGES = 20
MAX_OCR_PAGES = 8
MIN_TEXT_LAYER_CHARS = 25
EXTRACTOR_VERSION = 2

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".tif": "image/tiff",
               ".tiff": "image/tiff", ".webp": "image/webp"}  # fmt: skip
DOCUMENT_TYPES = {**IMAGE_TYPES, ".pdf": "application/pdf", ".txt": "text/plain"}


@dataclass
class Extraction:
    text: str = ""
    method: str = ""  # "text-layer", "ocr", "text-layer+ocr", "text" or "none"
    pages: int = 0
    ocr_pages: int = 0
    date_stamp: str | None = None
    stamp_text: str = ""
    notes: list[str] = field(default_factory=list)


def tesseract_version() -> str | None:
    if shutil.which("tesseract") is None:
        return None
    try:
        import pytesseract

        return str(pytesseract.get_tesseract_version())
    except Exception:  # noqa: BLE001 - any failure means OCR is unavailable
        return None


def _ocr(image, config: str = "--psm 6") -> str:
    import pytesseract

    return pytesseract.image_to_string(image, lang="eng", config=config)


def _prepare_scan(image):
    """Greyscale, and small scans upscaled, which is what Tesseract reads best."""
    from PIL import ImageOps

    grey = ImageOps.grayscale(image)
    if grey.width < 1600:
        factor = 1600 / grey.width
        grey = grey.resize((int(grey.width * factor), int(grey.height * factor)))
    return ImageOps.autocontrast(grey)


def _tidy(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def extract_document(data: bytes, filename: str) -> Extraction:
    suffix = Path(filename).suffix.lower()
    if suffix == ".txt":
        return Extraction(text=data.decode("utf-8", errors="replace").strip(), method="text", pages=1)
    if suffix == ".pdf":
        return _extract_pdf(data)
    if suffix in IMAGE_TYPES:
        if tesseract_version() is None:
            return Extraction(method="none", pages=1, notes=["OCR is unavailable: Tesseract isn't installed."])
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        return Extraction(text=_tidy(_ocr(_prepare_scan(image))), method="ocr", pages=1, ocr_pages=1)
    raise ValueError(f"can't read {suffix or 'this kind of'} files; use PDF, PNG, JPEG, TIFF, WebP or TXT")


def _extract_pdf(data: bytes) -> Extraction:
    import pypdfium2

    pdf = pypdfium2.PdfDocument(data)
    result = Extraction(pages=len(pdf))
    has_ocr = tesseract_version() is not None
    texts, used_layer = [], False
    for index in range(min(len(pdf), MAX_PAGES)):
        page = pdf[index]
        layer = page.get_textpage().get_text_range().strip()
        if len(layer) >= MIN_TEXT_LAYER_CHARS:
            texts.append(layer)
            used_layer = True
        elif has_ocr and result.ocr_pages < MAX_OCR_PAGES:
            image = page.render(scale=300 / 72).to_pil()
            texts.append(_ocr(_prepare_scan(image)))
            result.ocr_pages += 1
        elif not has_ocr:
            result.notes.append(f"Page {index + 1} is a scan and OCR is unavailable: Tesseract isn't installed.")
        else:
            result.notes.append(f"Page {index + 1} wasn't read: at most {MAX_OCR_PAGES} pages are read by OCR.")
    if len(pdf) > MAX_PAGES:
        result.notes.append(f"Only the first {MAX_PAGES} of {len(pdf)} pages were read.")
    result.text = _tidy("\n\n".join(texts))
    result.method = (
        "text-layer+ocr" if used_layer and result.ocr_pages else "text-layer" if used_layer
        else "ocr" if result.ocr_pages else "none"
    )  # fmt: skip
    return result


# ---------- Photo date stamps ----------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}  # fmt: skip
_CONFUSIONS = str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})


def parse_date_stamp(text: str) -> str | None:
    """The first date in OCR'd stamp text, as YYYY-MM-DD. Accepts 2026/11/12, 12/11/2026, 12 Nov 2026."""
    words = re.sub(r"[^\w/.:\- ]", " ", text)
    numeric = words.translate(_CONFUSIONS)
    candidates = []
    for found in re.finditer(r"(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})", numeric):
        candidates.append((int(found[1]), int(found[2]), int(found[3])))
    for found in re.finditer(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", numeric):
        candidates.append((int(found[3]), int(found[2]), int(found[1])))
    for found in re.finditer(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", words):
        month = _MONTHS.get(found[2].lower())
        if month:
            candidates.append((int(found[3].translate(_CONFUSIONS)), month, int(found[1])))
    for year, month, day in candidates:
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue
    return None


def _stamp_region(image):
    width, height = image.size
    return image.crop((int(width * 0.45), int(height * 0.8), width, height))


def _isolate_stamp_colour(region, red_min: int, blue_max: int, green: tuple[int, int]):
    """Keep the bright orange pixels of a camera stamp; everything else goes white, then enlarge."""
    from PIL import Image

    rgb = region.convert("RGB")
    mask = Image.new("L", rgb.size, 255)
    source, target = rgb.load(), mask.load()
    for x in range(rgb.width):
        for y in range(rgb.height):
            r, g, b = source[x, y]
            if r > red_min and b < blue_max and green[0] < g < green[1]:
                target[x, y] = 0
    return mask.resize((mask.width * 3, mask.height * 3))


def _plausible(stamp: str | None) -> bool:
    return stamp is not None and 1990 <= int(stamp[:4]) <= date.today().year + 1


def read_photo(data: bytes) -> Extraction:
    """Read the date stamp several ways (two colour masks, then greyscale) and keep the date most
    readings agree on, so one misread digit doesn't decide it. Implausible years are ignored."""
    from collections import Counter

    from PIL import Image, ImageOps

    if tesseract_version() is None:
        return Extraction(method="none", pages=1, notes=["OCR is unavailable: Tesseract isn't installed."])
    region = _stamp_region(Image.open(io.BytesIO(data)))
    digits = "--psm 7 -c tessedit_char_whitelist=0123456789/:-. "
    grey = ImageOps.autocontrast(ImageOps.grayscale(region)).resize((region.width * 2, region.height * 2))
    passes = [
        (_isolate_stamp_colour(region, 210, 90, (100, 200)), digits),
        (_isolate_stamp_colour(region, 200, 110, (90, 210)), digits),
        (grey, digits),
        (grey, "--psm 6"),
    ]
    readings = [_ocr(image, config).strip() for image, config in passes]
    votes = Counter(stamp for text in readings if _plausible(stamp := parse_date_stamp(text)))
    text = " | ".join(dict.fromkeys(r for r in readings if r))
    if not votes:
        return Extraction(method="ocr", pages=1, ocr_pages=1, stamp_text=text,
                          notes=["No date stamp could be read from the photo."])  # fmt: skip
    (stamp, count), *others = votes.most_common()
    notes = [f"Readings disagreed; {count} of {len(readings)} read {stamp}."] if others else []
    return Extraction(method="ocr", pages=1, ocr_pages=1, date_stamp=stamp, stamp_text=text, notes=notes)
