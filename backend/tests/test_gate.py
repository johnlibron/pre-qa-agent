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


def test_a_file_added_or_removed_after_the_run_makes_it_stale(client):
    run = save_run(client, "EXP-1001")
    added = client.post("/reports/EXP-1001/files", files={"file": ("note.txt", b"Insurer note.", "text/plain")},
                        data={"kind": "document", "attachment": "insurance"})  # fmt: skip
    assert added.status_code == 201
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "stale"
    again = save_run(client, "EXP-1001")
    assert client.get(f"/runs/{again['id']}/gate").json()["state"] != "stale"
    assert client.delete(f"/reports/EXP-1001/files/{added.json()['id']}").status_code == 204
    assert client.get(f"/runs/{again['id']}/gate").json()["state"] == "stale"


def test_a_rule_added_after_the_run_makes_it_stale(client):
    from tests.test_custom_rules import LATE_RECEIPT

    run = save_run(client, "EXP-1001")
    assert client.post("/rules", json=LATE_RECEIPT).status_code == 201
    assert client.post("/releases", json={"by": "Sam Reviewer"}).status_code == 201
    stale = client.get(f"/runs/{run['id']}/gate").json()
    assert stale["state"] == "stale" and "rules" in stale["reason"]


def test_the_run_records_the_report_as_it_was_checked_not_as_it_is_when_saved(client):
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1001"}).json()
    report = client.get("/reports/EXP-1001").json()["report"]
    client.put("/reports/EXP-1001", json=report | {"title": report["title"] + " (edited mid-check)"})
    run = client.post("/runs", json={"report_id": "EXP-1001", "model": "offline", "findings": quick["findings"],
                                     "checked": quick["checked"]}).json()  # fmt: skip
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "stale"


def test_a_blank_name_is_refused(client):
    run = save_run(client, "INC-2001")
    assert override(client, run["id"], "INC-001", by="   ").status_code == 422
    clean = save_run(client, "EXP-1001")
    assert client.post(f"/runs/{clean['id']}/release", json={"by": "   "}).status_code == 422


def test_a_released_report_edited_afterwards_gets_a_new_run(client):
    run = save_run(client, "EXP-1001")
    assert client.post(f"/runs/{run['id']}/release", json={"by": "Sam Reviewer"}).status_code == 201
    report = client.get("/reports/EXP-1001").json()["report"]
    client.put("/reports/EXP-1001", json=report | {"title": report["title"] + " (v2)"})
    again = save_run(client, "EXP-1001")
    assert again["id"] != run["id"] and not again["duplicate"]
    assert client.get(f"/runs/{again['id']}/gate").json()["state"] == "ready"


def test_a_write_that_loses_a_race_answers_409_not_500(client, settings):
    from app.db import Release, make_sessionmaker

    run = save_run(client, "EXP-1001")
    sessions = make_sessionmaker(settings.database_url)
    with sessions.begin() as session:  # another request's release, committed after this one's checks ran
        session.add(Release(run_id=run["id"], by="Someone Else"))
    with sessions.begin() as session:
        from app.db import Run

        assert session.get(Run, run["id"]).release is not None
    from app.main import committed

    def clash():
        with sessions.begin() as session:
            session.add(Release(run_id=run["id"], by="Sam Reviewer"))
            committed(session, "Run already released.")

    import fastapi

    with pytest.raises(fastapi.HTTPException) as refused:
        clash()
    assert refused.value.status_code == 409


def test_a_file_added_during_the_quick_checks_leaves_the_run_stale(client):
    service = client.app.state.service
    real = service._quick

    def upload_meanwhile(prepared):
        found = real(prepared)
        client.post("/reports/EXP-1001/files", files={"file": ("late.txt", b"Late note.", "text/plain")},
                    data={"kind": "document", "attachment": "insurance"})  # fmt: skip
        return found

    service._quick = upload_meanwhile
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1001"}).json()
    service._quick = real
    run = client.post("/runs", json={"report_id": "EXP-1001", "model": "offline", "findings": quick["findings"],
                                     "checked": quick["checked"]}).json()  # fmt: skip
    assert client.get(f"/runs/{run['id']}/gate").json()["state"] == "stale"


def test_checked_must_be_two_hashes(client):
    review = client.post("/review", json={"report_id": "EXP-1001"}).json()
    bad = client.post("/runs", json={"report_id": "EXP-1001", "model": "offline", "findings": review["findings"],
                                     "checked": {"report": "x" * 5000, "rules": ""}})  # fmt: skip
    assert bad.status_code == 422


def open_blockers(client, run_id: str) -> list[str]:
    return [b["rule_id"] for b in client.get(f"/runs/{run_id}/gate").json()["blockers"] if b["override"] is None]


def override_all(client, run_id: str, reason: str = REASON, by: str = "Sam Reviewer", rule_ids=None):
    ids = open_blockers(client, run_id) if rule_ids is None else rule_ids
    return client.post(f"/runs/{run_id}/overrides/all", json={"by": by, "reason": reason, "rule_ids": ids})


def test_override_all_overrides_every_open_blocker_with_one_reason(client):
    run = save_run(client, "INC-2001")
    assert (
        override(client, run["id"], "INC-001", reason="Checked INC-001 on its own with the site lead.").status_code
        == 201
    )
    assert override_all(client, run["id"], reason="fine").status_code == 422  # too short
    assert override_all(client, run["id"], by="").status_code == 422  # no name
    assert client.get(f"/runs/{run['id']}/gate").json()["open"] == 3  # nothing written by a refused call

    done = override_all(client, run["id"])
    assert done.status_code == 201
    gate_now = done.json()
    assert gate_now["state"] == "ready" and gate_now["open"] == 0
    reasons = {b["rule_id"]: b["override"]["reason"] for b in gate_now["blockers"]}
    assert reasons["INC-001"].startswith("Checked INC-001")  # an earlier override is kept as it was
    assert {reasons[r] for r in ("INC-003", "INC-006", "INC-008")} == {REASON}
    assert {b["override"]["by"] for b in gate_now["blockers"]} == {"Sam Reviewer"}

    again = override_all(client, run["id"])
    assert again.status_code == 422 and "nothing" in again.json()["detail"]
    withdrawn = client.delete(f"/runs/{run['id']}/overrides/INC-006")
    assert withdrawn.status_code == 200 and withdrawn.json()["open"] == 1  # each is still its own override


def test_override_all_follows_the_release_override_switch(client):
    run = save_run(client, "INC-2001")
    client.put("/switches/release_override", json={"on": False, "report_types": None, "by": "Sam Reviewer"})
    assert override_all(client, run["id"]).status_code == 403
    assert client.get(f"/runs/{run['id']}/gate").json()["open"] == 4


def test_override_all_refuses_when_the_open_findings_changed_since_the_reviewer_looked(client):
    run = save_run(client, "INC-2001")
    seen = open_blockers(client, run["id"])
    assert len(seen) == 4
    override(client, run["id"], "INC-001")  # someone else, in another tab
    stale = override_all(client, run["id"], rule_ids=seen)
    assert stale.status_code == 409 and "changed" in stale.json()["detail"]
    missing = override_all(client, run["id"], rule_ids=seen[1:-1])  # one the reviewer never saw
    assert missing.status_code == 409
    assert client.get(f"/runs/{run['id']}/gate").json()["open"] == 3  # nothing written
    assert override_all(client, run["id"]).status_code == 201


def test_a_rule_the_model_did_not_answer_blocks_even_when_could_not_run_does_not():
    unanswered = {"rule_id": "X-001", "severity": "critical", "status": "not_run", "unanswered": True}
    assert gate.blocks(unanswered, blocks_not_run=False)
    assert not gate.blocks({**unanswered, "severity": "warning"}, blocks_not_run=False)


def test_the_plan_marks_its_could_not_run_cards_as_unanswered(client):
    plan = client.post("/evaluations/plan", json={"report_id": "EXP-1002"}).json()
    assert plan["waiting"] and all(f["unanswered"] for f in plan["waiting"])
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    assert not any(f["unanswered"] for f in quick["findings"])


def test_a_run_whose_unchecked_rule_the_model_did_not_answer_is_not_a_duplicate(settings):
    with TestClient(create_app(settings.model_copy(update={"gate_blocks_not_run": False}), OfflineJudge())) as client:
        first = save_run(client, "VAL-3002")
        assert client.get(f"/runs/{first['id']}/gate").json()["state"] == "ready"
        findings = client.post("/review", json={"report_id": "VAL-3002"}).json()["findings"]
        marked = [{**f, "unanswered": f["status"] == "not_run" and f["severity"] == "critical"} for f in findings]
        assert any(f["unanswered"] for f in marked)
        again = client.post("/runs", json={"report_id": "VAL-3002", "model": "offline", "findings": marked}).json()
        assert again["duplicate"] is False and again["id"] != first["id"]
        assert client.get(f"/runs/{again['id']}/gate").json()["state"] == "blocked"
