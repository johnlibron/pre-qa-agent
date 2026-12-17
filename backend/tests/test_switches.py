from tests.test_gate import save_run
from tests.test_models import choosing
from tests.test_validation import OVERRIDE, broken

BY = {"by": "Sam Admin"}


def switch(client, name, on, report_types=None):
    response = client.put(f"/switches/{name}", json={"on": on, "report_types": report_types, **BY})
    assert response.status_code == 200, response.text
    return response.json()


def test_every_switch_starts_from_its_default(client):
    listed = {s["name"]: s for s in client.get("/switches").json()}
    assert set(listed) == {"pre_qa", "release_override", "validation_override", "model_choice"}
    assert all(
        s["on"] and s["default"] and s["report_types"] is None and s["changed_by"] is None for s in listed.values()
    )


def test_a_change_is_recorded_with_who_made_it(client):
    changed = switch(client, "pre_qa", True, ["expense_claim"])
    assert (
        changed["report_types"] == ["expense_claim"] and changed["changed_by"] == "Sam Admin" and changed["changed_at"]
    )
    assert client.put("/switches/nope", json={"on": True, **BY}).status_code == 404
    assert client.put("/switches/pre_qa", json={"on": True}).status_code == 422  # who is required
    assert client.put("/switches/pre_qa", json={"on": True, "report_types": [], **BY}).status_code == 422
    typo = client.put("/switches/pre_qa", json={"on": True, "report_types": ["valuaton"], **BY})
    assert typo.status_code == 422 and "valuaton" in typo.json()["detail"]


def test_pre_qa_can_be_rolled_out_to_some_report_types_first(client):
    switch(client, "pre_qa", True, ["expense_claim"])
    assert client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).status_code == 200
    refused = client.post("/evaluations/quick", json={"report_id": "INC-2001"})
    assert (
        refused.status_code == 403 and refused.json()["detail"] == "Pre-QA is switched off for incident report reports."
    )
    for path, body in [
        ("/evaluations/plan", {"report_id": "INC-2001"}),
        ("/evaluations", {"report_id": "INC-2001", "rule_ids": ["INC-008"]}),
        ("/review", {"report_id": "INC-2001"}),
        ("/runs", {"report_id": "INC-2001", "model": "offline", "findings": []}),
    ]:
        assert client.post(path, json=body).status_code == 403, path
    report = client.get("/reports/INC-2001").json()["report"]
    assert client.post("/review/inline", json=report).status_code == 403
    assert client.get("/reports/INC-2001/features").json()["pre_qa"] is False
    assert client.get("/reports/EXP-1002/features").json()["pre_qa"] is True


def test_release_overrides_can_be_switched_off(client):
    run_id, blocker = save_run(client, "INC-2001")["id"], "INC-001"
    switch(client, "release_override", False)
    assert client.get(f"/runs/{run_id}/gate").json()["can_override"] is False
    body = {"rule_id": blocker, "by": "Sam Reviewer", "reason": "Checked with the site manager by phone today."}
    refused = client.post(f"/runs/{run_id}/overrides", json=body)
    assert refused.status_code == 403
    switch(client, "release_override", True)
    assert client.post(f"/runs/{run_id}/overrides", json=body).status_code == 201


def test_validation_overrides_follow_their_switch(client):
    broken(client)
    switch(client, "validation_override", False)
    assert client.get("/reports/EXP-1002/validation").json()["can_override"] is False
    body = {"report_id": "EXP-1002", "validation_override": OVERRIDE}
    assert client.post("/evaluations/quick", json=body).status_code == 403
    switch(client, "validation_override", True, ["expense_claim"])
    assert client.post("/evaluations/quick", json=body).status_code == 200


def test_model_choice_can_be_switched_off(settings, monkeypatch):
    with choosing(settings, monkeypatch) as client:
        assert client.get("/reports/VAL-3001/features").json()["models"] == ["offline", "second-opinion"]
        switch(client, "model_choice", False)
        assert client.get("/reports/VAL-3001/features").json()["models"] == ["offline"]
        chosen = {"report_id": "VAL-3001", "model": "second-opinion"}
        assert client.post("/evaluations/plan", json=chosen).status_code == 403
        assert client.post("/evaluations/plan", json={**chosen, "model": "offline"}).status_code == 200
        switch(client, "model_choice", True, ["expense_claim"])
        compile_both = {"title": "t", "body": "Some rule text here.", "model": "second-opinion",
                        "applies_to": ["expense_claim", "property_valuation"]}  # fmt: skip
        assert client.post("/rules/compile", json=compile_both).status_code == 403


def put(client, name, report_types):
    return client.put(f"/switches/{name}", json={"on": True, "report_types": report_types, **BY})


def test_a_type_already_on_a_switch_can_stay_after_its_reports_go(client):
    report = {**client.get("/reports/EXP-1002").json()["report"], "id": "UP-1", "type": "lease_review"}
    assert client.put("/reports/UP-1", json=report).status_code in (200, 201)
    switch(client, "model_choice", True, ["lease_review"])
    assert client.delete("/reports/UP-1").status_code == 204
    kept = put(client, "model_choice", ["expense_claim", "lease_review"])
    assert kept.status_code == 200, kept.text
    assert put(client, "model_choice", ["lease_reviews"]).status_code == 422


def test_any_report_type_the_app_holds_can_be_chosen(client):
    report = {**client.get("/reports/EXP-1002").json()["report"], "id": "UP-2", "type": "lease-review"}
    assert client.put("/reports/UP-2", json=report).status_code in (200, 201)
    assert put(client, "pre_qa", ["lease-review"]).status_code == 200
