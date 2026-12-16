import csv
import io

import pytest
from fastapi.testclient import TestClient

from app import gate
from app.judge import OfflineJudge
from app.main import create_app

REASON = "The insurer confirmed by phone; the note is on file."


def save_run(client, report_id: str) -> dict:
    review = client.post("/review", json={"report_id": report_id}).json()
    return client.post(
        "/runs", json={"report_id": report_id, "model": "offline", "findings": review["findings"]}
    ).json()


def override(client, run_id: str, rule_id: str, reason: str = REASON, by: str = "Sam Reviewer"):
    return client.post(f"/runs/{run_id}/overrides", json={"rule_id": rule_id, "by": by, "reason": reason})


def test_only_critical_findings_that_flagged_or_could_not_run_block():
    def f(severity, status):
        return {"rule_id": "X-001", "severity": severity, "status": status}

    assert gate.blocks(f("critical", "flagged")) and gate.blocks(f("critical", "not_run"))
    assert not gate.blocks(f("critical", "not_run"), blocks_not_run=False)
    assert not gate.blocks(f("warning", "flagged")) and not gate.blocks(f("critical", "passed"))


def test_a_clean_report_is_ready_and_can_be_released_once(client):
    run = save_run(client, "EXP-1001")
    ready = client.get(f"/runs/{run['id']}/gate").json()
    assert ready["state"] == "ready" and ready["blockers"] == [] and ready["open"] == 0
    released = client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"})
    assert released.status_code == 201 and released.json()["state"] == "released"
    assert released.json()["released"]["by"] == "Sam Reviewer"
    again = client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"})
    assert again.status_code == 409 and "closed" in again.json()["detail"]
    assert client.get("/runs", params={"report_id": "EXP-1001"}).json()[0]["released"]["by"] == "Sam Reviewer"


def test_blocking_findings_hold_the_release_until_each_is_overridden_with_a_reason(client):
    run = save_run(client, "INC-2001")
    blocked = client.get(f"/runs/{run['id']}/gate").json()
    ids = [b["rule_id"] for b in blocked["blockers"]]
    assert blocked["state"] == "blocked" and ids == ["INC-001", "INC-003", "INC-006", "INC-008"]
    refused = client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"})
    assert (
        refused.status_code == 409 and "4 blocking finding(s) still open (INC-001, INC-003" in refused.json()["detail"]
    )

    assert override(client, run["id"], "INC-001", reason="fine").status_code == 422  # too short
    assert override(client, run["id"], "INC-011").status_code == 422  # not blocking
    assert override(client, run["id"], "INC-001", by="").status_code == 422  # no name
    first = override(client, run["id"], "INC-001")
    assert first.status_code == 201 and first.json()["open"] == 3
    assert first.json()["blockers"][0]["override"]["by"] == "Sam Reviewer"
    assert override(client, run["id"], "INC-001").status_code == 409  # once per finding

    withdrawn = client.delete(f"/runs/{run['id']}/overrides/INC-001")
    assert withdrawn.status_code == 200 and withdrawn.json()["open"] == 4
    for rule_id in ids:
        override(client, run["id"], rule_id)
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "ready"
    assert client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"}).status_code == 201

    assert client.delete(f"/runs/{run['id']}/overrides/INC-001").status_code == 409  # closed after release
    rows = list(csv.DictReader(io.StringIO(client.get("/runs/export.csv").text)))
    row = next(r for r in rows if r["run_id"] == run["id"] and r["rule_id"] == "INC-001")
    assert row["override_by"] == "Sam Reviewer" and row["override_reason"] == REASON and row["released_by"]


def test_a_changed_report_or_a_newer_run_makes_the_gate_stale(client):
    run = save_run(client, "EXP-1001")
    report = client.get("/reports/EXP-1001").json()["report"]
    report["title"] = report["title"] + " (amended)"
    assert client.put("/reports/EXP-1001", json=report).status_code == 200
    stale = client.get(f"/runs/{run['id']}/gate").json()
    assert stale["state"] == "stale" and "changed after this run" in stale["reason"]
    assert client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"}).status_code == 409

    newer = save_run(client, "EXP-1001")  # same findings, so the same run, now checked against the edit
    assert newer["id"] == run["id"] and client.get(f"/runs/{run['id']}/gate").json()["state"] == "ready"

    assert client.delete("/reports/EXP-1001").status_code == 204  # back to the sample: changed again
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "stale"


def test_overriding_a_check_that_could_not_run_is_optional(settings):
    with TestClient(create_app(settings.model_copy(update={"gate_blocks_not_run": False}), OfflineJudge())) as client:
        run = save_run(client, "VAL-3002")
        assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "ready"
    with TestClient(create_app(settings, OfflineJudge())) as client:
        gated = client.get(f"/runs/{save_run(client, 'VAL-3002')['id']}/gate").json()
        assert gated["state"] == "blocked" and {b["status"] for b in gated["blockers"]} == {"not_run"}


@pytest.mark.parametrize("path", ["/runs/nope/gate"])
def test_an_unknown_run_is_404(client, path):
    assert client.get(path).status_code == 404
    assert override(client, "nope", "X-001").status_code == 404
