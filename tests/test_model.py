"""模型门禁测试：等级不下调、原文逐字、数字回溯、行动覆盖与措辞拦截。"""

from __future__ import annotations

import copy
import json

import pytest
from conftest import good_output, load_sample

from contract_review.domain.analysis import CaseValidationError
from contract_review.domain.facts import build_draft
from contract_review.domain.model import (
    ModelOutputError,
    allowed_numbers,
    validate_action_edits,
    validate_model_output,
)


def draft() -> dict:
    return build_draft(load_sample())


def valid_output(monkey_draft: dict | None = None) -> tuple[dict, dict]:
    payload = monkey_draft or draft()
    return payload, good_output(payload["model_input"])


def test_good_output_passes_every_gate() -> None:
    payload, output = valid_output()
    review = validate_model_output(output, payload)
    assert len(review["finding_notes"]) == 14
    assert len(review["revisions"]) == 14
    assert 3 <= len(review["actions"]) <= 8


def test_extra_key_is_rejected() -> None:
    payload, output = valid_output()
    output["notes"] = []
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "键" in str(exc.value)


def test_severity_cannot_be_downgraded() -> None:
    payload, output = valid_output()
    output["finding_notes"][0]["severity"] = "低"
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "等级" in str(exc.value)


def test_quote_must_be_verbatim() -> None:
    payload, output = valid_output()
    for entry in output["revisions"]:
        if entry["before_quote"]:
            entry["before_quote"] = "本条约定与本合同实际文本并不一致的内容片段示例"
            break
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "原文片段" in str(exc.value)


def test_quote_is_null_only_when_no_clause() -> None:
    payload, output = valid_output()
    for entry in output["revisions"]:
        if entry["before_quote"] is None:
            entry["before_quote"] = "乙方应于到货后十五个工作日内完成验收并出具结论"
            break
    with pytest.raises(ModelOutputError):
        validate_model_output(output, payload)


def test_revision_must_change_the_text() -> None:
    payload, output = valid_output()
    for entry in output["revisions"]:
        if entry["before_quote"]:
            entry["after_text"] = entry["before_quote"]
            break
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "未构成修订" in str(exc.value)


def test_invented_number_is_rejected() -> None:
    payload, output = valid_output()
    output["finding_notes"][0]["impact"] = "该条风险会让赔付金额达到 987654.32 元，必须重点关注。"
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "987654.32" in str(exc.value)


def test_banned_commitment_phrase_is_rejected() -> None:
    payload, output = valid_output()
    output["summary"] = output["summary"] + "本合同无任何风险，可直接签。"
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "无任何风险" in str(exc.value)


def test_actions_must_cover_blocking_findings() -> None:
    payload, output = valid_output()
    blocking = {"F-R04", "F-R06", "F-K11", "F-K21"}
    safe = [
        row["finding_id"]
        for row in payload["hard_facts"]["findings"]
        if row["finding_id"] not in blocking
    ]
    output["actions"] = [
        {
            "action_id": f"A{index}",
            "text": "与对方确认该条风险的处理方式与责任人",
            "owner": "我方",
            "related_ids": [safe[index - 1]],
            "priority": index,
        }
        for index in range(1, 4)
    ]
    with pytest.raises(ModelOutputError) as exc:
        validate_model_output(output, payload)
    assert "未被任何行动覆盖" in str(exc.value)


def test_action_owner_must_be_allowed() -> None:
    payload, output = valid_output()
    output["actions"][0]["owner"] = "外包团队"
    with pytest.raises(ModelOutputError):
        validate_model_output(output, payload)


def test_action_edits_rerun_gates_and_keep_model_output() -> None:
    payload, output = valid_output()
    review = validate_model_output(output, payload)
    original = copy.deepcopy(review)
    edited = validate_action_edits(
        {"A1": "与对方律师核对高风险条目的责任分配与赔付上限"}, review, payload
    )
    assert edited["actions"][0]["text"].startswith("与对方律师")
    assert review == original
    with pytest.raises(CaseValidationError):
        validate_action_edits({"A99": "不存在"}, review, payload)


def test_allowed_numbers_exclude_hash_fields() -> None:
    payload = draft()
    numbers = allowed_numbers(payload)
    digest = payload["input_sha256"]
    assert digest not in numbers
    assert any(token.isdigit() for token in numbers)
    assert json.dumps(sorted(numbers)) != "[]"
