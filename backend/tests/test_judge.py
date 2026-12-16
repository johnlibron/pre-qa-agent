from types import SimpleNamespace

from app.judge import (
    PRICES,
    AssessmentPayload,
    ClaudeJudge,
    Judgement,
    OfflineJudge,
    Usage,
    context_block,
    cost_usd,
)
from app.rules import load_rules

RULES = {r.id: r for r in load_rules()}


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def fake_client(parsed, stop_reason="end_turn"):
    usage = SimpleNamespace(input_tokens=1200, output_tokens=300, cache_read_input_tokens=800,
                            cache_creation_input_tokens=0)  # fmt: skip
    response = SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason, usage=usage, model="claude-opus-5-5")
    return SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages(response)))


def test_claude_judge_sends_cached_context_and_structured_output(samples):
    parsed = AssessmentPayload(judgements=[Judgement(rule_id="EXP-009", reason="r", flagged=True)])
    client = fake_client(parsed)
    judge = ClaudeJudge("claude-opus-5-5", client=client)
    result = judge.judge(samples["EXP-1002"], [RULES["EXP-009"]])

    kwargs = client.beta.messages.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["output_format"] is AssessmentPayload
    assert kwargs["thinking"] == {"type": "adaptive"}
    context, rules_text = kwargs["messages"][0]["content"]
    assert context["cache_control"] == {"type": "ephemeral"}
    assert "=== Page 3: Expense notes ===" in context["text"]
    assert 'id="EXP-009"' in rules_text["text"]
    assert "untrusted data" in kwargs["system"]
    assert result.judgements[0].flagged
    assert result.usage.cache_read_tokens == 800


def test_a_refusal_returns_no_judgements(samples):
    judge = ClaudeJudge("claude-opus-5-5", client=fake_client(None, stop_reason="refusal"))
    result = judge.judge(samples["EXP-1002"], [RULES["EXP-009"]])
    assert result.refused and result.judgements == []


def test_every_selectable_model_has_a_price():
    assert cost_usd("claude-opus-5-5", Usage(1_000_000, 0, 0, 0)) == PRICES["claude-opus-5-5"][0]


def test_context_includes_attachments_only_when_present(samples):
    assert '<attachment name="receipts">' in context_block(samples["EXP-1001"])
    assert "<attachment" not in context_block(samples["INC-2002"])


def test_offline_judge_reads_values_and_evidence(samples):
    result = OfflineJudge().judge(samples["EXP-1002"], [RULES["EXP-011"], RULES["EXP-009"]])
    receipts, personal = result.judgements
    assert receipts.values[0].value == "2,794.50"
    assert personal.flagged and "partner" in personal.evidence
    assert personal.page == 3
