"""Generate the sample reports' documents and photos: ``python tools/make_sample_files.py``.

Everything here is made up and drawn by this script, so the files can be shared freely and rebuilt
exactly. They are realistic enough to exercise the real readers:

* a scanned title search (PNG): slightly rotated, grey, speckled, so it needs Tesseract OCR;
* a two-page strata report (PDF): page 1 has a text layer, page 2 is a scanned image, so one file
  goes through both the text-layer path and OCR;
* site photos (JPEG) with an orange camera date stamp in the bottom-right corner.
"""

from __future__ import annotations

import io
import random
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "app" / "samples" / "files"
FONTS = Path("/usr/share/fonts/truetype")
SERIF = FONTS / "liberation" / "LiberationSerif-Regular.ttf"
SERIF_BOLD = FONTS / "liberation" / "LiberationSerif-Bold.ttf"
MONO_BOLD = FONTS / "dejavu" / "DejaVuSansMono-Bold.ttf"


def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


# ---------- Scans ----------


def scanned_page(title: str, lines: list[str], seed: int, width: int = 1240, height: int = 1754) -> Image.Image:
    """An A4 page at 150 dpi, printed, then scanned: grey paper, a slight tilt, specks and blur."""
    rng = random.Random(seed)
    page = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(page)
    draw.rectangle((70, 70, width - 70, height - 70), outline=120, width=2)
    draw.text((110, 110), title, font=font(SERIF_BOLD, 40), fill=25)
    draw.line((110, 170, width - 110, 170), fill=60, width=2)
    y = 210
    for line in lines:
        draw.text((110, y), line, font=font(SERIF, 30), fill=30)
        y += 52
    for _ in range(900):
        x, y = rng.randrange(width), rng.randrange(height)
        draw.point((x, y), fill=rng.randrange(120, 200))
    page = page.rotate(rng.uniform(-0.7, 0.7), resample=Image.BICUBIC, fillcolor=235)
    return page.filter(ImageFilter.GaussianBlur(0.6))


# ---------- A PDF with a text page and a scanned page, written by hand ----------


def _pdf_text(lines: list[str]) -> bytes:
    body = ["BT", "/F1 18 Tf", "72 770 Td", "(Strata report for Strata Plan 48117) Tj", "/F1 11 Tf", "0 -30 Td"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        body += [f"({escaped}) Tj", "0 -18 Td"]
    body.append("ET")
    return "\n".join(body).encode("latin-1")


def text_and_scan_pdf(text_lines: list[str], scan: Image.Image) -> bytes:
    jpeg = io.BytesIO()
    scan.convert("L").save(jpeg, "JPEG", quality=80)
    image = jpeg.getvalue()
    text = zlib.compress(_pdf_text(text_lines))
    draw_image = b"q 595 0 0 842 0 0 cm /Im1 Do Q"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> "
        b"/Contents 6 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im1 7 0 R >> >> "
        b"/Contents 8 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(text) + text + b"\nendstream",
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 "
        b"/Filter /DCTDecode /Length %d >>\nstream\n" % (scan.width, scan.height, len(image)) + image + b"\nendstream",
        b"<< /Length %d >>\nstream\n" % len(draw_image) + draw_image + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


# ---------- Photos ----------


def _sky_and_ground(draw: ImageDraw.ImageDraw, width: int, height: int, horizon: int) -> None:
    for y in range(horizon):
        shade = int(150 + 90 * y / horizon)
        draw.line((0, y, width, y), fill=(shade - 40, shade - 10, 255))
    draw.rectangle((0, horizon, width, height), fill=(92, 128, 70))


def _noise(image: Image.Image, seed: int) -> Image.Image:
    rng = random.Random(seed)
    pixels = image.load()
    for _ in range(image.width * image.height // 12):
        x, y = rng.randrange(image.width), rng.randrange(image.height)
        r, g, b = pixels[x, y]
        d = rng.randrange(-18, 18)
        pixels[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
    return image.filter(ImageFilter.GaussianBlur(0.8))


def _stamp(image: Image.Image, text: str) -> Image.Image:
    draw = ImageDraw.Draw(image)
    face = font(MONO_BOLD, 38)
    box = draw.textbbox((0, 0), text, font=face)
    x, y = image.width - (box[2] - box[0]) - 36, image.height - (box[3] - box[1]) - 40
    draw.text((x + 2, y + 2), text, font=face, fill=(60, 30, 0))
    draw.text((x, y), text, font=face, fill=(255, 150, 20))
    return image


def photo_front(stamp: str, seed: int, storeys: int = 2) -> Image.Image:
    image = Image.new("RGB", (1280, 960))
    draw = ImageDraw.Draw(image)
    _sky_and_ground(draw, 1280, 960, 560)
    top = 560 - 170 * storeys
    draw.rectangle((300, top, 980, 700), fill=(160, 82, 60))
    draw.polygon([(260, top), (640, top - 170), (1020, top)], fill=(70, 70, 78))
    for row in range(storeys):
        for col in range(3):
            x, y = 360 + col * 220, top + 40 + row * 170
            draw.rectangle((x, y, x + 140, y + 100), fill=(190, 215, 235), outline=(240, 240, 240), width=6)
    draw.rectangle((590, 560, 690, 700), fill=(90, 60, 40))
    draw.rectangle((0, 700, 1280, 960), fill=(120, 120, 118))
    return _stamp(_noise(image, seed), stamp)


def photo_wall_crack(stamp: str, seed: int) -> Image.Image:
    rng = random.Random(seed)
    image = Image.new("RGB", (1280, 960), (225, 218, 205))
    draw = ImageDraw.Draw(image)
    draw.rectangle((380, 420, 900, 960), fill=(70, 80, 90))
    draw.rectangle((395, 435, 635, 960), fill=(150, 180, 200))
    draw.rectangle((645, 435, 885, 960), fill=(150, 180, 200))
    x, y = 830, 420
    points = [(x, y)]
    while y > 30:
        x += rng.randrange(-6, 26)
        y -= rng.randrange(18, 34)
        points.append((x, y))
    draw.line(points, fill=(60, 52, 45), width=5)
    return _stamp(_noise(image, seed), stamp)


def photo_damp_wall(stamp: str, seed: int) -> Image.Image:
    rng = random.Random(seed)
    image = Image.new("RGB", (1280, 960), (205, 200, 190))
    draw = ImageDraw.Draw(image)
    for _ in range(60):
        cx, cy, r = rng.randrange(150, 900), rng.randrange(450, 800), rng.randrange(30, 120)
        draw.ellipse((cx - r, cy - r // 2, cx + r, cy + r // 2), fill=(165 - rng.randrange(20), 140, 105))
    draw.rectangle((0, 820, 1280, 960), fill=(110, 110, 108))
    return _stamp(_noise(image, seed), stamp)


def photo_living_room(stamp: str, seed: int) -> Image.Image:
    image = Image.new("RGB", (1280, 960), (232, 228, 220))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 640, 1280, 960), fill=(170, 130, 95))
    draw.rectangle((700, 180, 1180, 520), fill=(160, 200, 230), outline=(250, 250, 250), width=10)
    draw.rectangle((120, 470, 560, 650), fill=(80, 90, 110))
    draw.rectangle((120, 420, 560, 480), fill=(95, 105, 125))
    return _stamp(_noise(image, seed), stamp)


# ---------- The samples ----------


def main() -> None:
    val1 = OUT / "VAL-3001"
    val2 = OUT / "VAL-3002"
    val1.mkdir(parents=True, exist_ok=True)
    val2.mkdir(parents=True, exist_ok=True)

    scanned_page(
        "TITLE SEARCH",
        [
            "Search date: 3 November 2026",
            "Land: Lot 4 on Strata Plan 48117",
            "Address: 14 Wattle Grove, Riverbend",
            "Registered owner: private",
            "Area: 612 sqm",
            "Encumbrances: drainage easement 2 m wide along the rear boundary.",
            "Caveats: none recorded.",
            "",
            "This is a copy of the register as at the search date.",
        ],
        seed=11,
    ).save(val1 / "title-search-scan.png", optimize=True)

    levy_scan = scanned_page(
        "STRATA REPORT - PAGE 2: LEVIES AND WORKS",
        [
            "Special levies",
            "A special levy of $18,000 per lot was raised in August 2026",
            "to repair water leaks in the garages. Instalments are due",
            "in February and August 2027.",
            "",
            "Major works",
            "Garage membrane replacement, scheduled for March 2027.",
            "",
            "Disputes",
            "No litigation is current.",
        ],
        seed=12,
    )
    (val1 / "strata-report.pdf").write_bytes(
        text_and_scan_pdf(
            [
                "Prepared 2 November 2026 for Townhouse 4, 14 Wattle Grove, Riverbend.",
                "Owners corporation: six lots.",
                "Administrative fund: in credit.",
                "Capital works fund: in credit, below the ten-year plan.",
                "Insurance: building cover current to 30 June 2027.",
                "Levies and works: see page 2.",
            ],
            levy_scan,
        )
    )

    photo_front("2026/11/12 10:42", seed=21).save(val1 / "photo-front.jpg", quality=82)
    photo_wall_crack("2026/11/12 10:51", seed=22).save(val1 / "photo-rear-crack.jpg", quality=82)
    photo_damp_wall("2025/03/04 14:07", seed=23).save(val1 / "photo-garage-wall.jpg", quality=82)

    photo_front("2026/11/18 09:15", seed=31, storeys=3).save(val2 / "photo-building.jpg", quality=82)
    photo_living_room("2026/11/18 09:24", seed=32).save(val2 / "photo-living.jpg", quality=82)
    print(f"wrote {sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob('*.*'))}")


if __name__ == "__main__":
    main()
