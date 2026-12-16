import pytest
from fastapi.testclient import TestClient

from app.judge import ClaudeJudge, JudgeUnavailable, OfflineJudge
from app.main import create_app
from app.service import model_choices


class SecondOpinion(OfflineJudge):
    """The offline stand-in under another name, so a test can tell which judge answered."""

    name = "second-opinion"


def choosing(settings, monkeypatch):
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: SecondOpinion())
    app = create_app(settings.model_copy(update={"preqa_models": "offline, second-opinion ,offline"}), OfflineJudge())
    return TestClient(app)


def test_the_default_comes_first_and_each_model_once(settings):
    s = settings.model_copy(update={"preqa_model": "a", "preqa_models": "b, a ,c,,b"})
    assert model_choices(s) == ["a", "b", "c"]


def test_info_lists_the_models_a_request_may_choose(client):
    info = client.get("/info").json()
    assert info["model"] == "offline" and info["models"] == ["offline"]


def test_each_request_can_choose_its_model(settings, monkeypatch):
    with choosing(settings, monkeypatch) as client:
        assert client.get("/info").json()["models"] == ["offline", "second-opinion"]
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001", "model": "second-opinion"}).json()
        assert plan["model"] == "second-opinion"
        batch = {"report_id": "VAL-3001", "rule_ids": plan["batches"][0]}
        default = client.post("/evaluations", json=batch).json()
        chosen = client.post("/evaluations", json={**batch, "model": "second-opinion"}).json()
        assert default["model"] == "offline" and chosen["model"] == "second-opinion"
        assert not chosen["cached"]  # each model has its own cache entries
        assert client.post("/evaluations", json={**batch, "model": "second-opinion"}).json()["cached"]
        review = client.post("/review", json={"report_id": "EXP-1002", "model": "second-opinion"}).json()
        assert review["model"] == "second-opinion"


def test_a_model_that_is_not_offered_is_refused(client):
    for path, body in [
        ("/evaluations/plan", {"report_id": "VAL-3001", "model": "claude-opus-5-5"}),
        ("/review", {"report_id": "VAL-3001", "model": "claude-opus-5-5"}),
        ("/evaluations", {"report_id": "VAL-3001", "rule_ids": ["VAL-009"], "model": "claude-opus-5-5"}),
        ("/rules/try", {"report_id": "EXP-1002", "model": "claude-opus-5-5", "rule": TRIED}),
        ("/rules/compile", {"title": "t", "body": "Some rule text.", "applies_to": ["expense_claim"],
                            "model": "claude-opus-5-5"}),
    ]:  # fmt: skip
        response = client.post(path, json=body)
        assert response.status_code == 422, path
        assert response.json()["detail"] == "claude-opus-5-5 isn't offered here; choose one of offline"
    inline = client.post("/review/inline", json=client.get("/reports/EXP-1002").json()["report"],
                         params={"model": "claude-opus-5-5"})  # fmt: skip
    assert inline.status_code == 422


TRIED = {"id": "ACME-001", "title": "Big claims", "bucket": "code", "severity": "warning", "pack": "acme",
         "applies_to": ["expense_claim"], "when": {"gt": ["$.fields.total_claimed", 1]}, "wording": "Big."}  # fmt: skip


def test_the_inline_review_and_try_rule_use_the_chosen_model(settings, monkeypatch):
    with choosing(settings, monkeypatch) as client:
        report = client.get("/reports/EXP-1002").json()["report"]
        inline = client.post("/review/inline", json=report, params={"model": "second-opinion"}).json()
        assert inline["model"] == "second-opinion"
        tried = client.post("/rules/try", json={"report_id": "EXP-1002", "model": "second-opinion", "rule": TRIED})
        assert tried.status_code == 200


def test_an_extra_gemini_model_without_its_key_is_listed_but_unavailable(settings):
    s = settings.model_copy(update={"preqa_models": "gemini:gemini-3.5-flash-lite", "gemini_api_key": ""})
    with TestClient(create_app(s)) as client:  # the default model still starts
        assert client.get("/info").json()["models"] == ["offline", "gemini:gemini-3.5-flash-lite"]
        review = client.post("/review", json={"report_id": "EXP-1002", "model": "gemini:gemini-3.5-flash-lite"})
        assert review.status_code == 503 and "GEMINI_API_KEY" in review.json()["detail"]


def test_claude_without_credentials_is_unavailable_not_an_error():
    class NoCredentials:
        class beta:
            class messages:
                @staticmethod
                def parse(**_):
                    raise TypeError("Could not resolve authentication method. Expected either api_key or auth_token")

    judge = ClaudeJudge("claude-haiku-5-5", client=NoCredentials())
    with pytest.raises(JudgeUnavailable, match="ANTHROPIC_API_KEY"):
        judge.structured("system", ["block"], OfflineJudge)
