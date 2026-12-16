import json

import httpx
import pytest

from app import engine
from app import judge as judges
from app.config import Settings
from app.judge import SYSTEM_PROMPT, AssessmentPayload, GeminiJudge, JudgeUnavailable, Usage, cost_usd, inline_schema
from app.rules import load_rules
from app.service import make_judge

RULES = {r.id: r for r in load_rules()}


def gemini(handler) -> GeminiJudge:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiJudge("gemini-3.8-flash", "test-key", client=client, sleep=lambda seconds: None)


def answer(payload: dict | str, **extra) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {
            "promptTokenCount": 2000,
            "cachedContentTokenCount": 500,
            "candidatesTokenCount": 150,
            "thoughtsTokenCount": 50,
        },  # fmt: skip
        **extra,
    }


def test_the_request_has_the_system_prompt_both_blocks_the_schema_and_the_key(samples):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json=answer({"judgements": [{"rule_id": "VAL-009", "reason": "r", "flagged": True}]})
        )

    result = gemini(handler).judge(samples["VAL-3001"], [RULES["VAL-009"]])
    request = seen[0]
    assert request.url.path.endswith("/models/gemini-3.8-flash:generateContent")
    assert request.headers["x-goog-api-key"] == "test-key" and "key=" not in str(request.url)
    body = json.loads(request.content)
    assert body["systemInstruction"]["parts"][0]["text"] == SYSTEM_PROMPT
    report, rules = body["contents"][0]["parts"]
    assert "=== Page 1: Summary ===" in report["text"] and '<rule id="VAL-009"' in rules["text"]
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["temperature"] == 0
    assert "$ref" not in json.dumps(config["responseJsonSchema"])
    assert [j.rule_id for j in result.judgements] == ["VAL-009"] and result.model == "gemini:gemini-3.8-flash"
    assert (result.usage.input_tokens, result.usage.cache_read_tokens, result.usage.output_tokens) == (1500, 500, 200)


def test_rate_limits_bad_keys_and_blocked_prompts_are_explained(samples):
    report, rules = samples["VAL-3001"], [RULES["VAL-009"]]
    with pytest.raises(JudgeUnavailable, match="rate limit"):
        gemini(lambda r: httpx.Response(429, json={})).judge(report, rules)
    bad_key = httpx.Response(400, json={"error": {"message": "API key not valid."}})
    with pytest.raises(JudgeUnavailable, match="API key not valid"):
        gemini(lambda r: bad_key).judge(report, rules)
    blocked = gemini(lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    findings, _, _ = engine.judge_batch(report, rules, blocked)
    assert findings[0].status == "not_run" and "declined" in findings[0].reason


def test_a_busy_or_rate_limited_gemini_is_tried_again_before_giving_up(samples):
    report, rules = samples["VAL-3001"], [RULES["VAL-012"]]
    replies = [httpx.Response(503, json={"error": {"message": "high demand"}}),
               httpx.Response(429, json={}, headers={"retry-after": "7"}),
               httpx.Response(200, json=answer({"judgements": []}))]  # fmt: skip
    waits = []
    judge = gemini(lambda r: replies.pop(0))
    judge.sleep = waits.append
    judge.structured("s", ["b"], AssessmentPayload)
    assert waits == [5.0, 7.0] and not replies

    calls = []
    busy = gemini(lambda r: calls.append(r) or httpx.Response(503, json={"error": {"message": "high demand"}}))
    with pytest.raises(JudgeUnavailable, match="busy and still was after two retries"):
        busy.judge(report, rules)
    assert len(calls) == 3


def test_a_spent_daily_quota_is_not_retried_and_says_when_it_resets(samples):
    body = {"error": {"code": 429, "message": "You exceeded your current quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "79609s"}]}}  # fmt: skip
    calls = []
    judge = gemini(lambda r: calls.append(r) or httpx.Response(429, json=body))
    with pytest.raises(JudgeUnavailable, match=r"free daily quota of 20 requests .* used up\. It resets in about 22 h"):
        judge.judge(samples["VAL-3001"], [RULES["VAL-012"]])
    assert len(calls) == 1

    per_minute = {"error": {"code": 429, "details": [{"retryDelay": "33s"}]}}
    replies = [httpx.Response(429, json=per_minute), httpx.Response(200, json=answer({"judgements": []}))]
    waits = []
    judge = gemini(lambda r: replies.pop(0))
    judge.sleep = waits.append
    judge.structured("s", ["b"], AssessmentPayload)
    assert waits == [33.0]


def test_thought_parts_are_ignored_and_a_garbled_answer_is_retried(samples):
    replies = iter(
        [
            answer("{not json"),
            {"candidates": [{"content": {"parts": [
                {"text": "thinking about it", "thought": True},
                {"text": json.dumps({"judgements": [{"rule_id": "VAL-013", "reason": "Selling words.",
                                                     "flagged": True, "evidence": "a must-see"}]})},
            ]}}]},
        ]
    )  # fmt: skip
    findings, _, _ = engine.judge_batch(
        samples["VAL-3001"], [RULES["VAL-013"]], gemini(lambda r: httpx.Response(200, json=next(replies)))
    )
    assert findings[0].status == "flagged" and findings[0].evidence == "a must-see"


def test_an_error_that_is_not_json_is_still_explained(samples):
    html = httpx.Response(502, text="<html><body>Bad gateway</body></html>")
    with pytest.raises(JudgeUnavailable, match="Gemini answered 502: <html>"):
        gemini(lambda r: html).judge(samples["VAL-3001"], [RULES["VAL-012"]])
    odd = httpx.Response(400, json={"error": "bad"})
    with pytest.raises(JudgeUnavailable, match="Gemini answered 400"):
        gemini(lambda r: odd).judge(samples["VAL-3001"], [RULES["VAL-012"]])


def test_a_daily_quota_resetting_within_the_hour_says_minutes(samples):
    body = {"error": {"code": 429, "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]},
        {"retryDelay": "600s"}]}}  # fmt: skip
    with pytest.raises(JudgeUnavailable, match="resets in about 10 min"):
        gemini(lambda r: httpx.Response(429, json=body)).judge(samples["VAL-3001"], [RULES["VAL-012"]])


def test_gemini_needs_a_key_and_its_cost_follows_the_configured_prices(monkeypatch):
    monkeypatch.setattr(judges, "GEMINI_PRICES", {"in": 0.0, "out": 0.0})
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        make_judge(Settings(preqa_model="gemini:gemini-3.8-flash", gemini_api_key=""))
    judge = make_judge(Settings(preqa_model="gemini:gemini-3.8-flash", gemini_api_key="k"))
    assert isinstance(judge, GeminiJudge) and judge.name == "gemini:gemini-3.8-flash"
    usage = Usage(input_tokens=600_000, cache_read_tokens=400_000, output_tokens=1_000_000)
    assert cost_usd(judge.name, usage) == 0  # the free tier
    make_judge(Settings(preqa_model="gemini:gemini-3.8-flash", gemini_api_key="k", gemini_price_in=0.3,
                        gemini_price_out=2.5))  # fmt: skip
    assert cost_usd(judge.name, usage) == pytest.approx(2.8)


def test_schemas_are_sent_with_every_reference_expanded():
    schema = inline_schema(AssessmentPayload)
    assert "$defs" not in schema and "$ref" not in json.dumps(schema)
    judgement = schema["properties"]["judgements"]["items"]
    assert judgement["required"] == ["rule_id", "reason", "flagged"]
    assert judgement["properties"]["values"]["items"]["properties"].keys() == {"label", "value"}
