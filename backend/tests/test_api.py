def test_reports_list_and_detail(client):
    reports = client.get("/reports").json()
    assert {r["id"] for r in reports} == {"EXP-1001", "EXP-1002", "INC-2001", "INC-2002", "VAL-3001", "VAL-3002"}
    detail = client.get("/reports/EXP-1001").json()
    assert detail["source"] == "sample"
    assert [p["title"] for p in detail["pages"]][:2] == ["Summary", "Itinerary"]
    assert detail["inputs"] == ["receipts", "report"]
    assert client.get("/reports/NOPE").status_code == 404


def test_info(client):
    info = client.get("/info").json()
    assert info["offline"] is True
    assert info["packs"] == ["expense-claim", "incident-report", "property-valuation"]


def test_quick_plan_evaluate_and_save(client):
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    assert quick["findings"][0]["status"] == "flagged"
    assert {f["bucket"] for f in quick["findings"]} <= {"code", "text"}

    plan = client.post("/evaluations/plan", json={"report_id": "EXP-1002"}).json()
    assert plan["model"] == "offline"
    assert sum(len(b) for b in plan["batches"]) == plan["llm_rules"] == 4

    batch = client.post("/evaluations", json={"report_id": "EXP-1002", "rule_ids": plan["batches"][0]}).json()
    assert batch["cached"] is False
    again = client.post("/evaluations", json={"report_id": "EXP-1002", "rule_ids": plan["batches"][0]}).json()
    assert again["cached"] is True

    findings = quick["findings"] + batch["findings"]
    run = client.post("/runs", json={"report_id": "EXP-1002", "model": "offline", "findings": findings})
    assert run.status_code == 201
    body = run.json()
    assert body["flagged_critical"] >= 5 and body["duplicate"] is False
    same = client.post("/runs", json={"report_id": "EXP-1002", "model": "offline", "findings": findings}).json()
    assert same["duplicate"] is True and same["id"] == body["id"]


def test_evaluate_rejects_rules_that_do_not_apply(client):
    response = client.post("/evaluations", json={"report_id": "EXP-1001", "rule_ids": ["INC-008"]})
    assert response.status_code == 422


def test_review_in_one_call(client):
    review = client.post("/review", json={"report_id": "INC-2002"}).json()
    statuses = {f["rule_id"]: f["status"] for f in review["findings"]}
    assert statuses["INC-010"] == "not_run"
    assert review["findings"][0]["status"] == "not_run"  # nothing flagged, so could-not-run comes first


def test_edit_a_sample_then_reset(client):
    report = client.get("/reports/EXP-1002").json()["report"]
    report["fields"]["approver"] = "Avery Chen"
    saved = client.put("/reports/EXP-1002", json=report).json()
    assert saved["source"] == "edited"
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    assert {f["rule_id"]: f["status"] for f in quick["findings"]}["EXP-005"] == "passed"
    assert client.delete("/reports/EXP-1002").status_code == 204
    assert client.get("/reports/EXP-1002").json()["source"] == "sample"


def test_upload_a_new_report_and_review_inline(client, samples):
    new = samples["INC-2002"].model_dump()
    new["id"] = "MY-1"
    assert client.put("/reports/MY-1", json=new).json()["source"] == "uploaded"
    assert client.put("/reports/OTHER", json=new).status_code == 422
    inline = client.post("/review/inline", json={**new, "id": "TMP-1"}).json()
    assert inline["report_id"] == "TMP-1"


def test_feedback_and_export(client):
    review = client.post("/review", json={"report_id": "INC-2001"}).json()
    run = client.post("/runs", json={"report_id": "INC-2001", "model": "offline",
                                     "findings": review["findings"]}).json()  # fmt: skip
    fb = client.post(f"/runs/{run['id']}/feedback", json={"rule_id": "INC-011", "mark": "wrong"})
    assert fb.status_code == 201
    assert client.post(f"/runs/{run['id']}/feedback", json={"rule_id": "EXP-001", "mark": "wrong"}).status_code == 422
    runs = client.get("/runs", params={"report_id": "INC-2001"}).json()
    assert runs[0]["feedback"][0]["mark"] == "wrong"
    csv_text = client.get("/runs/export.csv").text
    assert csv_text.splitlines()[0].startswith("run_id,run_at,report_id")
    assert "INC-011" in csv_text and ",wrong" in csv_text


def test_rules_endpoint(client):
    rules = client.get("/rules", params={"report_type": "incident_report"}).json()
    assert all("incident_report" in r["applies_to"] for r in rules)
    rule = client.get("/rules/EXP-011").json()
    assert rule["value_check"]["label"] == "Receipts total"
    assert rule["requires"] == ["receipts"]


def test_the_plan_carries_a_could_not_run_card_for_each_llm_rule(client):
    plan = client.post("/evaluations/plan", json={"report_id": "EXP-1002"}).json()
    waiting = plan["waiting"]
    assert [f["rule_id"] for f in waiting] == [rid for batch in plan["batches"] for rid in batch]
    assert {f["status"] for f in waiting} == {"not_run"} and {f["bucket"] for f in waiting} == {"llm"}
    assert all(f["severity"] in ("critical", "warning") and f["title"] for f in waiting)
