import csv
import io

import pytest

from app.reports import Report, load_samples
from app.validation import FieldSpec, ReportSchema, SchemaError, load_schemas, validate

OVERRIDE = {"by": "Sam Reviewer", "reason": "The approver is on leave; checking the rest now."}


def broken(client, report_id="EXP-1002"):
    report = client.get(f"/reports/{report_id}").json()["report"]
    del report["fields"]["submitted"]
    report["fields"]["total_claimed"] = "lots"
    report["sections"] = [s for s in report["sections"] if s["id"] != "declaration"]
    assert client.put(f"/reports/{report_id}", json=report).status_code == 200
    return report


def test_every_sample_keeps_to_its_schema():
    schemas = load_schemas()
    assert set(schemas) == {"expense_claim", "incident_report", "property_valuation"}
    for report in load_samples().values():
        assert validate(report, schemas[report.type]) == [], report.id


def test_problems_name_the_path_and_what_is_wrong(samples):
    report = samples["VAL-3001"].model_copy(deep=True)
    report.fields["valuer"]["name"] = "  "
    report.fields["comparables"][1]["sale_date"] = "21/06/2026"
    report.fields["market_value"] = -1
    report.fields["bedrooms"] = 2.5
    problems = {p.path: p.message for p in validate(report, load_schemas()["property_valuation"])}
    assert problems == {
        "fields.valuer.name": "is empty",
        "fields.comparables[1].sale_date": "must be a date (YYYY-MM-DD)",
        "fields.market_value": "must be at least 0",
        "fields.bedrooms": "must be a whole number",
    }


def test_null_optional_one_of_and_min_items():
    schema = ReportSchema(
        type="t",
        fields={
            "a": FieldSpec(type="string", nullable=True),
            "b": FieldSpec(type="string", optional=True),
            "c": FieldSpec(type="string", one_of=["x", "y"]),
            "d": FieldSpec(type="list", min_items=1),
            "e": FieldSpec(type="boolean"),
            "f": FieldSpec(type="date"),
        },
        sections=["s"],
    )
    report = Report(id="T-1", type="t", title="t", fields={"a": None, "c": "z", "d": [], "e": 1, "f": "2026-02-30"},
                    sections=[{"id": "s", "title": "S", "body": " "}])  # fmt: skip
    assert {p.path: p.message for p in validate(report, schema)} == {
        "fields.c": "must be one of x, y",
        "fields.d": "needs at least 1",
        "fields.e": "must be true or false",
        "fields.f": "must be a date (YYYY-MM-DD)",
        "sections.s": "is empty",
    }
    assert validate(report, None) == []


def test_a_malformed_schema_stops_start_up(tmp_path):
    (tmp_path / "bad.yaml").write_text("type: t\nfields:\n  a: {type: colour}\n")
    with pytest.raises(SchemaError, match="bad.yaml"):
        load_schemas(tmp_path)


def test_a_valid_report_needs_no_override(client):
    v = client.get("/reports/EXP-1002/validation").json()
    assert v == {
        "report_id": "EXP-1002",
        "valid": True,
        "problems": [],
        "can_override": True,
        "override_min_reason": 20,
    }
    assert client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).status_code == 200


def test_analysis_is_refused_until_overridden_with_a_reason(client):
    broken(client)
    v = client.get("/reports/EXP-1002/validation").json()
    assert not v["valid"] and {p["path"] for p in v["problems"]} == {
        "fields.submitted", "fields.total_claimed", "sections.declaration"
    }  # fmt: skip

    for path, body in [
        ("/evaluations/quick", {"report_id": "EXP-1002"}),
        ("/evaluations", {"report_id": "EXP-1002", "rule_ids": ["EXP-011"]}),
        ("/review", {"report_id": "EXP-1002"}),
        ("/runs", {"report_id": "EXP-1002", "model": "offline", "findings": []}),
    ]:
        refused = client.post(path, json=body)
        assert refused.status_code == 409, path
        assert refused.json()["detail"].startswith("EXP-1002 has 3 validation problems: fields.submitted is missing")

    short = {"report_id": "EXP-1002", "validation_override": {**OVERRIDE, "reason": "because"}}
    assert client.post("/evaluations/quick", json=short).status_code == 422
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002", "validation_override": OVERRIDE})
    assert quick.status_code == 200


def test_the_override_is_recorded_with_the_run_and_in_the_export(client):
    broken(client)
    run = client.post("/runs", json={"report_id": "EXP-1002", "model": "offline", "findings": [],
                                     "validation_override": OVERRIDE}).json()  # fmt: skip
    v = run["validation_override"]
    assert v["by"] == "Sam Reviewer" and v["reason"] == OVERRIDE["reason"] and len(v["problems"]) == 3
    assert client.get(f"/runs/{run['id']}").json()["validation_override"]["by"] == "Sam Reviewer"
    header = client.get("/runs/export.csv").text.splitlines()[0]
    assert header.endswith("validation_override_by,validation_override_reason")


def test_the_inline_review_takes_the_override_as_query_parameters(client, samples):
    report = samples["EXP-1002"].model_dump()
    del report["fields"]["submitted"]
    assert client.post("/review/inline", json=report).status_code == 409
    response = client.post("/review/inline", json=report,
                           params={"override_by": OVERRIDE["by"], "override_reason": OVERRIDE["reason"]})  # fmt: skip
    assert response.status_code == 200


def test_overriding_can_be_switched_off(settings):
    from fastapi.testclient import TestClient

    from app.judge import OfflineJudge
    from app.main import create_app

    with TestClient(create_app(settings.model_copy(update={"validation_override": False}), OfflineJudge())) as client:
        broken(client)
        assert client.get("/reports/EXP-1002/validation").json()["can_override"] is False
        body = {"report_id": "EXP-1002", "validation_override": OVERRIDE}
        assert client.post("/evaluations/quick", json=body).status_code == 403


@pytest.mark.parametrize(
    "params",
    [{"override_reason": OVERRIDE["reason"]}, {"override_by": "  a", "override_reason": OVERRIDE["reason"]}],
)
def test_a_half_given_inline_override_is_a_422_not_a_500(client, samples, params):
    report = samples["EXP-1002"].model_dump()
    del report["fields"]["submitted"]
    assert client.post("/review/inline", json=report, params=params).status_code == 422


def test_a_typo_in_a_schema_stops_start_up(tmp_path):
    (tmp_path / "typo.yaml").write_text("type: t\nfields:\n  a: {type: string, nulable: true}\n")
    with pytest.raises(SchemaError, match="typo.yaml"):
        load_schemas(tmp_path)


def test_a_number_must_be_finite():
    schema = ReportSchema(type="t", fields={"n": FieldSpec(type="number")})
    for bad in (float("nan"), float("inf")):
        report = Report(id="R-1", title="t", type="t", fields={"n": bad}, sections=[])
        assert [p.path for p in validate(report, schema)] == ["fields.n"]


def test_the_export_cannot_carry_a_spreadsheet_formula(client):
    broken(client)
    override = {"by": "=1+1", "reason": "+cmd|' /C calc'!A0 and more words to pass"}
    review = client.post("/review", json={"report_id": "EXP-1002", "validation_override": override}).json()
    client.post("/runs", json={"report_id": "EXP-1002", "model": "offline", "findings": review["findings"],
                               "validation_override": override})  # fmt: skip
    rows = list(csv.reader(io.StringIO(client.get("/runs/export.csv").text)))
    assert rows[-1][-2:] == ["'=1+1", "'+cmd|' /C calc'!A0 and more words to pass"]


def test_an_overridden_report_with_a_field_of_the_wrong_type_still_reviews(client):
    broken(client)  # total_claimed is "lots", and an LLM rule's value check reads it
    review = client.post("/review", json={"report_id": "EXP-1002", "validation_override": OVERRIDE})
    assert review.status_code == 200 and review.json()["findings"]
