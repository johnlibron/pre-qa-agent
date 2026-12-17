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


def test_compile_works_with_a_fallback_and_names_the_model_that_answered():
    from app import compiler
    from app.reports import load_samples
    from app.rules import load_rules
    from tests.test_compiler import THREE_SALES, ScriptedModel, draft

    class SpentModel(ScriptedModel):
        name = "gemini:spent"

        def structured(self, system, blocks, schema):
            raise JudgeUnavailable("Gemini's daily quota is spent.")

    stand_in = ScriptedModel(THREE_SALES)
    judge = FallbackJudge(SpentModel(), stand_in, rest_seconds=600)
    samples, rules = list(load_samples().values()), load_rules()
    compiled = compiler.compile_rule(
        draft("Flag when fewer than four comparable sales are listed."), judge, samples, rules
    )
    assert compiled.model == "scripted"

    healthy = FallbackJudge(ScriptedModel(THREE_SALES), stand_in, rest_seconds=600)
    assert compiler.compile_rule(draft("Fewer than four sales."), healthy, samples, rules).model == "scripted"


def test_a_review_names_the_fallback_that_answered(settings, monkeypatch):
    with app_with(settings, monkeypatch, Spent()) as client:
        review = client.post("/review", json={"report_id": "VAL-3001"}).json()
        assert review["model"] == "ollama:local" and "daily quota is spent" in review["fallback"]


def test_an_offline_fallback_is_labelled_offline(settings, monkeypatch):
    main = Spent()
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: OfflineJudge() if spec == "offline" else main)
    s = settings.model_copy(update={"preqa_fallback_model": "offline"})
    with TestClient(create_app(s, main)) as client:
        review = client.post("/review", json={"report_id": "VAL-3001"}).json()
        assert review["model"] == "offline"
        assert all(f["decided_by"].startswith("offline") for f in review["findings"] if f["bucket"] == "llm")


def test_a_main_model_without_its_key_starts_when_there_is_a_fallback(settings):
    s = settings.model_copy(update={"preqa_model": "gemini:x", "gemini_api_key": "", "preqa_fallback_model": "offline"})
    with TestClient(create_app(s)) as client:
        assert client.get("/info").json()["fallback_model"] == "offline"
        review = client.post("/review", json={"report_id": "VAL-3001"}).json()
        assert review["model"] == "offline" and "GEMINI_API_KEY" in review["fallback"]


def test_a_fallback_without_its_key_does_not_stop_start_up(settings):
    s = settings.model_copy(update={"preqa_fallback_model": "gemini:x", "gemini_api_key": ""})
    with TestClient(create_app(s)) as client:
        assert client.get("/info").json()["fallback_model"] == "gemini:x"


def test_while_the_main_model_rests_a_cached_fallback_answer_is_reused(settings, monkeypatch):
    main = Spent()
    with app_with(settings, monkeypatch, main) as client:
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001"}).json()
        batch = {"report_id": "VAL-3001", "rule_ids": plan["batches"][0]}
        client.post("/evaluations", json=batch)
        again = client.post("/evaluations", json=batch).json()
        assert again["cached"] and again["model"] == "ollama:local" and again["fallback"]


def test_asking_the_fallback_itself_gets_its_cached_answer_without_the_notice(settings, monkeypatch):
    fallback, main = Local(), Spent()
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: fallback if spec == "ollama:local" else main)
    s = settings.model_copy(update={"preqa_fallback_model": "ollama:local", "preqa_models": "ollama:local"})
    with TestClient(create_app(s, main)) as client:
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001"}).json()
        batch = {"report_id": "VAL-3001", "rule_ids": plan["batches"][0]}
        assert client.post("/evaluations", json=batch).json()["fallback"]
        direct = client.post("/evaluations", json={**batch, "model": "ollama:local"}).json()
        assert direct["cached"] and direct["fallback"] is None


def test_a_reused_fallback_answer_keeps_its_label(settings, monkeypatch):
    fallback, main = Local(), Spent()
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: fallback if spec == "ollama:local" else main)
    s = settings.model_copy(update={"preqa_fallback_model": "ollama:local", "preqa_models": "ollama:local"})
    with TestClient(create_app(s, main)) as client:
        client.post("/review", json={"report_id": "VAL-3001", "model": "ollama:local"})  # cached with no notice
        client.post("/review", json={"report_id": "EXP-1002"})  # the main model fails and rests
        review = client.post("/review", json={"report_id": "VAL-3001"}).json()
        assert review["model"] == "ollama:local" and "daily quota is spent" in review["fallback"]


def test_the_same_model_as_its_own_fallback_is_refused(settings):
    import pytest

    s = settings.model_copy(
        update={"preqa_model": "gemini:x", "gemini_api_key": "", "preqa_fallback_model": "gemini:x"}
    )
    with pytest.raises(ValueError, match="PREQA_FALLBACK_MODEL"):
        create_app(s)


def test_in_a_mixed_batch_each_verdict_is_labelled_by_the_model_that_gave_it(samples):
    from app import engine
    from app.rules import load_rules

    rules = [r for r in load_rules() if r.id in ("VAL-009", "VAL-013")]

    class SkipsOne(OfflineJudge):
        name = "gemini:partial"

        def judge(self, report, rules):
            if len(rules) == 1:
                raise JudgeUnavailable("Gemini's daily quota is spent.")
            result = super().judge(report, rules)
            return JudgeResult(result.judgements[:1], result.usage, "gemini-partial")

    judge = FallbackJudge(SkipsOne(), OfflineJudge(), rest_seconds=600)
    findings = engine.judge_batch(samples["VAL-3001"], rules, judge).findings
    labels = {f.rule_id: f.decided_by.startswith("offline") for f in findings}
    assert sorted(labels.values()) == [False, True], labels


def test_a_reused_answer_names_the_model_that_is_down_now(settings, monkeypatch):
    class Other(Spent):
        name = "gemini:other"

        def judge(self, report, rules):
            raise JudgeUnavailable("Can't reach the Gemini API (ConnectError).")

    fallback, main, other = Local(), Spent(), Other()
    judges = {"ollama:local": fallback, "gemini:other": other}
    monkeypatch.setattr("app.service.make_judge", lambda s, spec=None: judges.get(spec, main))
    s = settings.model_copy(update={"preqa_fallback_model": "ollama:local", "preqa_models": "gemini:other"})
    with TestClient(create_app(s, main)) as client:
        client.post("/review", json={"report_id": "VAL-3001"})  # cached while gemini:spent was down
        client.post("/review", json={"report_id": "EXP-1002", "model": "gemini:other"})  # now it rests
        review = client.post("/review", json={"report_id": "VAL-3001", "model": "gemini:other"}).json()
        assert "gemini:other" in review["fallback"] and "ConnectError" in review["fallback"]


def test_a_mixed_batch_is_not_cached(settings, monkeypatch):
    class SkipsOne(OfflineJudge):
        name = "gemini:partial"

        def judge(self, report, rules):
            if len(rules) == 1:
                raise JudgeUnavailable("Gemini's daily quota is spent.")
            result = super().judge(report, rules)
            return JudgeResult(result.judgements[:1], result.usage, "gemini-partial")

    with app_with(settings, monkeypatch, SkipsOne()) as client:
        client.app.state.service.judge.rest_seconds = 0  # each batch tries the main model first
        plan = client.post("/evaluations/plan", json={"report_id": "VAL-3001"}).json()
        batch = {"report_id": "VAL-3001", "rule_ids": next(b for b in plan["batches"] if len(b) > 1)}
        client.post("/evaluations", json=batch)
        client.app.state.service.judge.until = float("inf")  # resting: the fallback's entries are looked up too
        assert not client.post("/evaluations", json=batch).json()["cached"]
