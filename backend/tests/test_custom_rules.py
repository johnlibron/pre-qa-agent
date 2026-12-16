from app.db import make_sessionmaker
from app.judge import OfflineJudge
from app.rules import load_rules, parse_rule_file, to_markdown
from app.service import PreQaService

LATE_RECEIPT = {
    "id": "ACME-001",
    "title": "Claims over $3,000 name a second approver",
    "bucket": "code",
    "severity": "warning",
    "pack": "acme-policy",
    "section": "declaration",
    "applies_to": ["expense_claim"],
    "when": {"and": [{"gt": ["$.fields.total_claimed", 3000]}, {"absent": "$.fields.second_approver"}]},
    "wording": "A claim over $3,000 has no second approver.",
    "body": "* **Trigger:** total claimed over $3,000 and no second approver.",
}


def test_every_bundled_rule_survives_a_round_trip_through_markdown(tmp_path):
    for rule in load_rules():
        path = tmp_path / rule.file
        path.write_text(to_markdown(rule))
        again = parse_rule_file(path, pack=rule.pack)
        assert again.model_dump(exclude={"file"}) == rule.model_dump(exclude={"file"}), rule.id


def publish(client):
    response = client.post("/releases", json={"by": "Sam Reviewer"})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_new_rule_is_a_draft_until_a_release_makes_it_live(client, settings):
    created = client.post("/rules", json=LATE_RECEIPT)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"] == "custom" and body["pack"] == "acme-policy" and body["release"] == "added"
    assert body["markdown"].startswith("---\nid: ACME-001\n")
    assert not (settings.custom_rules_dir / "acme-policy" / body["file"]).exists()
    assert client.get("/rules/ACME-001").status_code == 404
    draft = client.get("/rules", params={"view": "draft"}).json()
    assert next(r for r in draft if r["id"] == "ACME-001")["release"] == "added"
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    assert "ACME-001" not in {f["rule_id"] for f in quick["findings"]}

    publish(client)
    assert (settings.custom_rules_dir / "acme-policy" / body["file"]).exists()
    quick = client.post("/evaluations/quick", json={"report_id": "EXP-1002"}).json()
    finding = next(f for f in quick["findings"] if f["rule_id"] == "ACME-001")
    assert finding["status"] == "flagged" and finding["pack"] == "acme-policy"
    assert "acme-policy" in client.get("/info").json()["packs"]


def test_custom_rules_load_again_after_a_restart(client, settings):
    client.post("/rules", json=LATE_RECEIPT)
    publish(client)
    client.post("/rules", json={**LATE_RECEIPT, "id": "ACME-002"})
    fresh = PreQaService(settings, make_sessionmaker(settings.database_url), OfflineJudge())
    assert fresh.rules_by_id["ACME-001"].source == "custom"
    assert [(c.rule_id, c.kind) for c in fresh.pending()] == [("ACME-002", "added")]


def test_ids_are_unique_and_bundled_rules_are_read_only(client):
    assert client.post("/rules", json={**LATE_RECEIPT, "id": "EXP-001"}).status_code == 409
    response = client.put("/rules/EXP-001", json={**LATE_RECEIPT, "id": "EXP-001"})
    assert response.status_code == 403
    assert client.delete("/rules/EXP-001").status_code == 403


def test_a_broken_rule_is_refused_with_the_reason_and_nothing_is_written(client, settings):
    response = client.post("/rules", json={**LATE_RECEIPT, "when": {"bogus": 1}})
    assert response.status_code == 422
    assert "unknown operator 'bogus'" in response.json()["detail"]
    llm_with_when = {**LATE_RECEIPT, "bucket": "llm"}
    assert "must not have `when`" in client.post("/rules", json=llm_with_when).json()["detail"]
    text_without_ask = {**LATE_RECEIPT, "bucket": "text"}
    assert "must ask the classifier" in client.post("/rules", json=text_without_ask).json()["detail"]
    for folder in (settings.custom_rules_dir, settings.custom_rules_dir.with_name("rules-drafts")):
        assert not folder.exists() or not any(folder.rglob("*.md"))


def test_editing_and_deleting_your_own_rule(client, settings):
    drafts = settings.custom_rules_dir.with_name("rules-drafts")
    client.post("/rules", json=LATE_RECEIPT)
    moved = client.put("/rules/ACME-001", json={**LATE_RECEIPT, "pack": "finance", "severity": "critical"})
    assert moved.status_code == 200 and moved.json()["severity"] == "critical"
    assert [p.parent.name for p in drafts.rglob("*.md")] == ["finance"]
    publish(client)
    assert [p.parent.name for p in settings.custom_rules_dir.rglob("*.md")] == ["finance"]
    assert client.delete("/rules/ACME-001").status_code == 204
    assert client.get("/rules/ACME-001").status_code == 200  # live until the next release
    publish(client)
    assert client.get("/rules/ACME-001").status_code == 404
    assert not any(settings.custom_rules_dir.rglob("*.md"))


def test_trying_a_draft_saves_nothing(client, settings):
    trial = client.post("/rules/try", json={"rule": LATE_RECEIPT, "report_id": "EXP-1002"}).json()
    assert trial["applies"] is True and trial["finding"]["status"] == "flagged"
    assert client.get("/rules/ACME-001").status_code == 404

    other_type = client.post("/rules/try", json={"rule": LATE_RECEIPT, "report_id": "INC-2001"}).json()
    assert other_type["applies"] is False and other_type["finding"] is None

    text_rule = {
        **LATE_RECEIPT,
        "bucket": "text",
        "when": {
            "ask": {"text": "$.sections.expense_notes", "question": "Is a partner mentioned?", "phrases": ["partner"]}
        },
    }
    finding = client.post("/rules/try", json={"rule": text_rule, "report_id": "EXP-1002"}).json()["finding"]
    assert finding["decided_by"] == "classifier" and finding["classifier"][0]["matched"] == ["partner"]

    llm_rule = {
        **LATE_RECEIPT,
        "bucket": "llm",
        "when": None,
        "offline": {"flag_when": {"contains_any": ["$.sections.expense_notes", ["partner"]]}},
    }
    finding = client.post("/rules/try", json={"rule": llm_rule, "report_id": "EXP-1002"}).json()["finding"]
    assert finding["status"] == "flagged" and finding["decided_by"] == "offline"
