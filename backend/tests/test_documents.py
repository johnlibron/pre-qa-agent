import io

import pytest
from PIL import Image

from app import documents
from app.reports import FileRef

OCR = documents.tesseract_version() is not None
needs_ocr = pytest.mark.skipif(not OCR, reason="Tesseract isn't installed")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2026/11/12 10:42", "2026-11-12"),
        ("2O26/11/I2 10:42", "2026-11-12"),
        ("12/11/2026", "2026-11-12"),
        ("taken 4 Mar 2025", "2025-03-04"),
        ("2026/13/45", None),
        ("no date here", None),
    ],
)
def test_date_stamps_are_parsed_through_common_ocr_confusions(text, expected):
    assert documents.parse_date_stamp(text) == expected


def test_a_pdf_text_layer_is_read_without_ocr(samples, settings):
    pdf = (settings.samples_dir / "files/VAL-3001/strata-report.pdf").read_bytes()
    result = documents.extract_document(pdf, "strata-report.pdf")
    assert result.pages == 2
    assert "Capital works fund" in result.text
    if not OCR:
        assert result.method == "text-layer"
        assert "Page 2 is a scan" in result.notes[0]


def test_unsupported_files_are_refused():
    with pytest.raises(ValueError, match="can't read .docx"):
        documents.extract_document(b"x", "letter.docx")


def test_a_sample_file_is_an_attachment_or_a_photo_and_stays_in_the_samples_folder():
    with pytest.raises(ValueError, match="either an attachment"):
        FileRef(path="files/a.png")
    with pytest.raises(ValueError, match="can't leave"):
        FileRef(path="../secrets.txt", attachment="x")


@needs_ocr
def test_ocr_reads_the_scanned_title_search_and_the_scanned_pdf_page(service, samples):
    files = {f.filename: f for f in service.list_files(samples["VAL-3001"])}
    title = files["title-search-scan.png"]
    assert title.method == "ocr"
    assert "612" in title.text and "easement" in title.text.lower()
    strata = files["strata-report.pdf"]
    assert strata.method == "text-layer+ocr" and strata.ocr_pages == 1
    assert "18,000" in strata.text


@needs_ocr
def test_ocr_reads_the_photo_date_stamps(service, samples):
    stamps = {f.filename: f.date_stamp for f in service.list_files(samples["VAL-3001"]) if f.kind == "photo"}
    assert stamps == {
        "photo-front.jpg": "2026-11-12",
        "photo-rear-crack.jpg": "2026-11-12",
        "photo-garage-wall.jpg": "2025-03-04",
    }


def png(text: str = "") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(out, "PNG")
    return out.getvalue()


def test_upload_list_fetch_and_delete_a_document(client):
    body = b"Strata report.\nA special levy of $9,000 was raised."
    created = client.post(
        "/reports/VAL-3002/files",
        files={"file": ("strata.txt", body, "text/plain")},
        data={"kind": "document", "attachment": "strata_report"},
    )
    assert created.status_code == 201, created.text
    file = created.json()
    assert file["method"] == "text" and "special levy" in file["text"]

    detail = client.get("/reports/VAL-3002").json()
    assert "strata_report" in detail["inputs"]
    assert any(f["id"] == file["id"] for f in detail["files"])

    content = client.get(f"/reports/VAL-3002/files/{file['id']}/content")
    assert content.content == body and content.headers["content-type"].startswith("text/plain")

    review = client.post("/review", json={"report_id": "VAL-3002"}).json()
    assert "VAL-011" not in {f["rule_id"] for f in review["findings"] if f["status"] == "not_run"}

    assert client.delete(f"/reports/VAL-3002/files/{file['id']}").status_code == 204
    assert client.get(f"/reports/VAL-3002/files/{file['id']}/content").status_code == 404
    assert "strata_report" not in client.get("/reports/VAL-3002").json()["inputs"]


def test_uploads_are_checked(client):
    def post(name, data, **form):
        return client.post("/reports/VAL-3002/files", files={"file": (name, data)}, data=form)

    assert "needs an attachment name" in post("a.txt", b"hi", kind="document").json()["detail"]
    assert "must be one of" in post("a.pdf", b"%PDF", kind="photo").json()["detail"]
    assert "must be one of" in post("a.exe", b"MZ", kind="document", attachment="x").json()["detail"]
    assert "empty" in post("a.txt", b"", kind="document", attachment="x").json()["detail"]
    assert post("a.png", png(), kind="photo", caption="Kitchen").status_code == 201
    assert client.post("/reports/NOPE/files", files={"file": ("a.txt", b"x")}).status_code == 404


def test_sample_files_are_served_but_cannot_be_deleted(client):
    files = client.get("/reports/VAL-3001/files").json()
    assert [f["source"] for f in files] == ["sample"] * 5
    image = client.get("/reports/VAL-3001/files/sample-0/content")
    assert image.headers["content-type"] == "image/png" and image.content[:4] == b"\x89PNG"
    assert client.delete("/reports/VAL-3001/files/sample-0").status_code == 403
