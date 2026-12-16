from tests.test_custom_rules import LATE_RECEIPT, publish

STRICTER = {**LATE_RECEIPT, "when": {"and": [{"gt": ["$.fields.total_claimed", 999999]},
                                            {"absent": "$.fields.second_approver"}]}}  # fmt: skip


def gate_check(result, name):
    return next(c for c in result["checks"] if c["name"] == name)


def test_nothing_to_release_is_a_409(client):
    assert client.post("/releases", json={"by": "Sam Reviewer"}).status_code == 409


def test_the_start_up_rules_are_release_1_and_each_release_is_recorded(client):
    first = client.get("/releases").json()
    assert first["live"] == 1 and first["releases"][0]["kind"] == "initial" and first["pending"] == []
    client.post("/rules", json=LATE_RECEIPT)
    assert client.get("/releases").json()["pending"] == [
        {"rule_id": "ACME-001", "kind": "added", "title": LATE_RECEIPT["title"]}
    ]
    released = publish(client)
    assert released["release"]["id"] == 2 and released["release"]["changes"][0]["kind"] == "added"
    assert released["gate"]["passed"] and all(c["passed"] for c in released["gate"]["checks"])
    listing = client.get("/releases").json()
    assert listing["live"] == 2 and listing["pending"] == [] and listing["releases"][0]["by"] == "Sam Reviewer"


def test_a_change_that_stops_a_rule_flagging_a_report_is_refused(client):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    client.put("/rules/ACME-001", json=STRICTER)
    check = client.post("/releases/check").json()
    catches = gate_check(check, "Code and classifier rules catch no fewer")
    assert not check["passed"] and not catches["passed"]
    assert "ACME-001 no longer flags EXP-1002" in catches["details"]

    refused = client.post("/releases", json={"by": "Sam Reviewer"})
    assert refused.status_code == 200 and refused.json()["release"] is None
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    assert next(f for f in quick["findings"] if f["rule_id"] == "ACME-001")["status"] == "flagged"  # still live
    assert client.get("/releases").json()["live"] == 2


def test_deleting_a_rule_passes_the_gate_with_a_note(client):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    client.delete("/rules/ACME-001")
    result = publish(client)["gate"]
    notes = gate_check(result, "Code and classifier rules catch no fewer")["notes"]
    assert "ACME-001 is removed or switched off: it flagged EXP-1002" in notes


def test_a_stale_compile_is_refused(client):
    client.post("/rules", json={**LATE_RECEIPT, "compiled_from": "000000000000"})
    check = client.post("/releases/check").json()
    stale = gate_check(check, "No stale compiles")
    assert not stale["passed"] and stale["details"][0].startswith("ACME-001")


def test_roll_back_restores_an_earlier_release(client):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    client.post("/rules", json={**LATE_RECEIPT, "id": "ACME-002"})
    assert client.post("/releases/1/rollback", json={"by": "Sam Reviewer"}).status_code == 409  # pending edit
    assert client.delete("/releases/pending").status_code == 204
    assert client.get("/releases").json()["pending"] == []

    back = client.post("/releases/1/rollback", json={"by": "Sam Reviewer"})
    assert back.status_code == 201 and back.json()["kind"] == "rollback"
    assert back.json()["changes"] == [{"rule_id": "ACME-001", "kind": "deleted", "title": LATE_RECEIPT["title"]}]
    assert client.get("/rules/ACME-001").status_code == 404
    assert client.get("/rules", params={"view": "draft"}).json() == client.get("/rules").json()
    assert client.post("/releases/99/rollback", json={"by": "Sam Reviewer"}).status_code == 404


def test_the_gate_runs_the_model_rule_tests(client):
    result = client.post("/releases/check").json()
    tests = gate_check(result, "Model rule tests pass (offline)")
    assert tests["passed"] and tests["notes"][0].endswith("rules tested") and not tests["notes"][0].startswith("0 ")


def test_turning_a_code_rule_into_an_llm_rule_cannot_drop_its_catches(client):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    llm = {**LATE_RECEIPT, "bucket": "llm", "when": None}
    assert client.put("/rules/ACME-001", json=llm).status_code == 200
    check = client.post("/releases/check").json()
    catches = gate_check(check, "Code and classifier rules catch no fewer")
    assert not check["passed"] and "ACME-001 no longer flags EXP-1002 (it is now an LLM rule)" in catches["details"]


def test_rolling_back_to_the_live_release_is_a_409(client):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    refused = client.post("/releases/2/rollback", json={"by": "Sam Reviewer"})
    assert refused.status_code == 409 and "already live" in refused.json()["detail"]


def test_a_draft_rule_can_be_read_before_it_is_released(client):
    client.post("/rules", json=LATE_RECEIPT)
    assert client.get("/rules/ACME-001").status_code == 404
    draft = client.get("/rules/ACME-001", params={"view": "draft"})
    assert draft.status_code == 200 and draft.json()["release"] == "added"


def test_a_swap_cut_short_is_finished_at_start_up(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(settings)) as client:
        client.post("/rules", json=LATE_RECEIPT)
        publish(client)
    live = settings.custom_rules_dir
    live.rename(live.with_name(f".{live.name}-old"))  # the process died between the two renames
    with TestClient(create_app(settings)) as client:
        assert client.get("/rules/ACME-001").status_code == 200
