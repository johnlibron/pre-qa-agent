from pathlib import Path

import pytest

from app.rules import Bucket, RuleFileError, load_rules, parse_rule_file


def test_bundled_packs_load():
    rules = load_rules()
    assert {r.pack for r in rules} == {"expense-claim", "incident-report", "property-valuation"}
    assert {r.bucket for r in rules} == set(Bucket)
    assert len({r.id for r in rules}) == len(rules)


def test_every_llm_rule_in_the_demo_has_an_offline_approximation_or_is_switched_off():
    for rule in load_rules():
        if rule.bucket == Bucket.LLM and not rule.disabled:
            assert rule.offline is not None, rule.id


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "X-001.md"
    path.write_text(text)
    return path


def test_a_code_rule_needs_an_expression(tmp_path):
    path = write(tmp_path, "---\nid: ABC-001\ntitle: t\nbucket: code\nseverity: critical\n"
                           "applies_to: [x]\nwording: w\n---\nbody")  # fmt: skip
    with pytest.raises(RuleFileError, match="(?s)X-001.md.*needs a `when`"):
        parse_rule_file(path)


def test_an_llm_rule_cannot_have_an_expression(tmp_path):
    path = write(tmp_path, "---\nid: ABC-001\ntitle: t\nbucket: llm\nseverity: critical\napplies_to: [x]\n"
                           "wording: w\nwhen: {eq: [1, 1]}\n---\nbody")  # fmt: skip
    with pytest.raises(RuleFileError, match="must not have `when`"):
        parse_rule_file(path)


def test_an_unknown_operator_names_the_file(tmp_path):
    path = write(tmp_path, "---\nid: ABC-001\ntitle: t\nbucket: code\nseverity: critical\napplies_to: [x]\n"
                           "wording: w\nwhen: {bogus: 1}\n---\nbody")  # fmt: skip
    with pytest.raises(RuleFileError, match="(?s)X-001.md.*unknown operator"):
        parse_rule_file(path)


def test_duplicate_ids_stop_loading(tmp_path):
    text = "---\nid: ABC-001\ntitle: t\nbucket: code\nseverity: warning\napplies_to: [x]\nwording: w\n" \
           "when: {eq: [1, 1]}\n---\nbody"  # fmt: skip
    (tmp_path / "a.md").write_text(text)
    (tmp_path / "b.md").write_text(text)
    with pytest.raises(RuleFileError, match="duplicate rule id ABC-001"):
        load_rules(tmp_path)


def test_tags_narrow_a_rule():
    rule = next(r for r in load_rules() if r.id == "EXP-013")
    assert rule.applies("expense_claim", ["public-sector"])
    assert not rule.applies("expense_claim", ["sales"])
    assert not rule.applies("incident_report", ["public-sector"])
