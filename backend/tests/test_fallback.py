from fastapi.testclient import TestClient

from app.judge import FallbackJudge, JudgeResult, JudgeUnavailable, OfflineJudge
from app.main import create_app


class Spent(OfflineJudge):
    """The main model, out of quota: every call is refused, and counted."""

    name = "gemini:spent"

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def judge(self, report, rules) -> JudgeResult:
        self.calls += 1
        raise JudgeUnavailable("Gemini's daily quota is spent; it resets at midnight Pacific time.")


class Local(OfflineJudge):
    name = "ollama:local"


def app_with(settings, monkeypatch, main):
    fallback = Local()
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: fallback if spec == "ollama:local" else main)
    s = settings.model_copy(update={"preqa_fallback_model": "ollama:local"})
    return TestClient(create_app(s, main))


def test_a_spent_model_falls_back_and_says_so(settings, monkeypatch):
    main = Spent()
    with app_with(settings, monkeypatch, main) as client:
        info = client.get("/info").json()
        assert info["model"] == "gemini:spent" and info["fallback_model"] == "ollama:local"
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001"}).json()
        batch = client.post("/evaluations", json={"report_id": "VAL-3001", "rule_ids": plan["batches"][0]}).json()
        assert batch["model"] == "ollama:local"
        assert "daily quota is spent" in batch["fallback"]
        assert all(f["status"] != "not_run" for f in batch["findings"])
        assert batch["cost_usd"] == 0  # priced as the model that answered


def test_the_main_model_rests_while_its_fallback_answers(settings, monkeypatch):
    main = Spent()
    with app_with(settings, monkeypatch, main) as client:
        client.post("/review", json={"report_id": "VAL-3001"})
        client.post("/review", json={"report_id": "EXP-1002"})
        assert main.calls == 1


def test_fallback_answers_are_not_cached_as_the_main_model(settings, monkeypatch):
    main = Spent()
    with app_with(settings, monkeypatch, main) as client:
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001"}).json()
        batch = {"report_id": "VAL-3001", "rule_ids": plan["batches"][0]}
        client.post("/evaluations", json=batch)
        main.calls = 0
        client.app.state.service.judge.until = 0  # the rest is over: the main model is asked again
        again = client.post("/evaluations", json=batch).json()
        assert main.calls == 1 and not again["cached"]


def test_when_both_are_down_the_error_names_both():
    class Down(OfflineJudge):
        name = "ollama:local"

        def judge(self, report, rules):
            raise JudgeUnavailable("Can't reach Ollama at http://localhost:11434.")

    judge = FallbackJudge(Spent(), Down(), rest_seconds=600)
    try:
        judge.judge(None, [])
    except JudgeUnavailable as error:
        assert "daily quota" in str(error) and "Can't reach Ollama" in str(error)
    else:
        raise AssertionError("expected JudgeUnavailable")


def test_without_a_fallback_nothing_changes(client):
    assert client.get("/info").json()["fallback_model"] is None
