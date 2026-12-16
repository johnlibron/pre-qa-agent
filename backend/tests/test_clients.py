import pytest

from tests.test_custom_rules import LATE_RECEIPT, publish
from tests.test_gate import save_run
from tests.test_validation import OVERRIDE


def quick(client, report_id):
    return {
        f["rule_id"]: f for f in client.post("/evaluations/quick", json={"report_id": report_id}).json()["findings"]
    }


def test_a_client_rule_runs_only_on_that_clients_reports(client):
    rule = client.get("/rules/HM-001").json()
    assert rule["clients"] == ["harbour-mutual"]
    valuations = {r["id"]: r for r in client.get("/reports").json() if r["type"] == "property_valuation"}
    assert {r["client"] for r in valuations.values()} == {"harbour-mutual"}

    stale = quick(client, "VAL-3001")
    assert stale["HM-001"]["status"] == "flagged"  # newest sale is 142 days before the valuation
    assert quick(client, "VAL-3002")["HM-001"]["status"] == "passed"  # one sold 65 days before

    report = client.get("/reports/VAL-3001").json()["report"]
    assert client.put("/reports/VAL-3001", json=report | {"client": "another-lender"}).status_code == 200
    assert "HM-001" not in quick(client, "VAL-3001")
    assert client.put("/reports/VAL-3001", json=report | {"client": None}).status_code == 200
    without = quick(client, "VAL-3001")
    assert "HM-001" not in without and without["VAL-003"]["status"] == "flagged"  # every client's rules still run


def test_a_custom_rule_can_name_its_clients(client):
    created = client.post("/rules", json={**LATE_RECEIPT, "clients": ["acme-corp"]})
    assert created.status_code == 201 and created.json()["clients"] == ["acme-corp"]
    assert "clients:\n- acme-corp\n" in created.json()["markdown"]
    publish(client)
    assert "ACME-001" not in quick(client, "EXP-1002")
    report = client.get("/reports/EXP-1002").json()["report"]
    client.put("/reports/EXP-1002", json=report | {"client": "acme-corp"})
    assert "ACME-001" in quick(client, "EXP-1002")


def test_a_badly_formed_client_is_refused(client):
    report = client.get("/reports/VAL-3001").json()["report"]
    assert client.put("/reports/VAL-3001", json=report | {"client": "Harbour Mutual"}).status_code == 422


@pytest.mark.parametrize("clients", [["Harbour Mutual"], []])
def test_a_rule_naming_a_client_no_report_can_have_is_refused(client, clients):
    assert client.post("/rules", json={**LATE_RECEIPT, "clients": clients}).status_code == 422


@pytest.mark.parametrize(
    ("sales", "status"),
    [
        (["2026-12-20"], "flagged"),  # after the valuation: not evidence of the market on the day
        (["2026-09-14", None], "passed"),
        ([None], "flagged"),
        (["2026-08-01", "2026-11-01"], "passed"),
    ],
)
def test_the_client_rule_wants_a_sale_from_the_three_months_before_the_valuation(client, sales, status):
    report = client.get("/reports/VAL-3002").json()["report"]
    template = report["fields"]["comparables"][0]
    report["fields"]["comparables"] = [{**template, "sale_date": d} for d in sales]
    client.put("/reports/VAL-3002", json=report)
    found = client.post("/evaluations/quick", json={"report_id": "VAL-3002", "validation_override": OVERRIDE})
    assert {f["rule_id"]: f for f in found.json()["findings"]}["HM-001"]["status"] == status


def test_a_rule_for_another_client_does_not_make_a_saved_run_stale(client):
    run = save_run(client, "EXP-1002")
    client.post("/rules", json={**LATE_RECEIPT, "clients": ["acme-corp"]})
    publish(client)
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] != "stale"


@pytest.mark.parametrize("clients", [["Harbour Mutual"], []])
def test_compiling_for_a_client_no_report_can_have_is_a_422_not_a_500(client, clients):
    body = {"title": "Recent sale", "body": "A comparable must have sold recently.",
            "applies_to": ["property_valuation"], "clients": clients}  # fmt: skip
    assert client.post("/rules/compile", json=body).status_code == 422
