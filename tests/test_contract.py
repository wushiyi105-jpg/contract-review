"""阶段 B 契约测试：清单、规则、评分、结论与输入校验。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import SAMPLE_PATH, load_sample
from typer.testing import CliRunner

from contract_review.domain.analysis import CaseValidationError, sha256_value
from contract_review.domain.facts import build_draft
from contract_review.iface.cli import app

runner = CliRunner()


def draft() -> dict:
    return build_draft(load_sample())


def test_sample_is_synthetic_and_complete() -> None:
    case = load_sample()
    assert case["case_id"] == "contract-review-synthetic-001"
    assert case["synthetic"] is True
    assert len(case["clauses"]) == 18
    assert len(case["documents"]) == 5
    assert case["sources"]


def test_checklist_statuses_are_scoped_to_primary_signal() -> None:
    facts = draft()["hard_facts"]
    status = {row["item_id"]: row["status"] for row in facts["checklist"]}
    assert facts["coverage"]["total"] == 21
    assert facts["coverage"]["covered"] == 15
    assert facts["coverage"]["missing"] == 4
    assert status["K11"] == "missing"
    assert status["K08"] == "missing"
    assert status["K21"] == "weak"
    assert status["K19"] == "weak"


def test_rules_hit_expected_ids_and_severity() -> None:
    facts = draft()["hard_facts"]
    hits = [(hit["rule_id"], hit["severity"]) for hit in facts["rules"]]
    assert hits == [
        ("R01", "中"),
        ("R03", "中"),
        ("R04", "高"),
        ("R06", "高"),
        ("R07", "中"),
        ("R08", "中"),
        ("R10", "低"),
        ("R11", "低"),
    ]


def test_risk_counts_and_conclusion() -> None:
    facts = draft()["hard_facts"]
    risk = facts["risk"]
    assert risk["high"] == 2
    assert risk["medium"] == 6
    assert risk["low"] == 6
    assert risk["blocking"] == 4
    assert risk["band"] == "中"
    assert facts["conclusion"] == "修改后签"
    assert facts["counts"]["findings_total"] == 14


def test_blocking_findings_and_document_gap() -> None:
    facts = draft()["hard_facts"]
    assert facts["blocking_finding_ids"] == ["F-R04", "F-R06", "F-K11", "F-K21"]
    assert [gap["doc_id"] for gap in facts["document_gaps"]] == ["D05"]
    assert facts["blocking_document_ids"] == ["D05"]


def test_findings_carry_authorized_evidence() -> None:
    payload = draft()
    evidence_ids = {row["evidence_id"] for row in payload["evidence"]}
    assert len(payload["candidates"]) == 14
    for finding in payload["candidates"]:
        assert finding["allowed_evidence_ids"]
        assert set(finding["allowed_evidence_ids"]) <= evidence_ids
        assert finding["severity"] in ("高", "中", "低")


def test_payment_ratio_must_sum_to_hundred() -> None:
    case = load_sample()
    case["commercial"]["payment_milestones"][0]["ratio_percent"] = 50
    with pytest.raises(CaseValidationError) as exc:
        build_draft(case)
    assert "100%" in str(exc.value)


def test_duplicate_clause_id_is_rejected() -> None:
    case = load_sample()
    case["clauses"].append(dict(case["clauses"][0]))
    with pytest.raises(CaseValidationError) as exc:
        build_draft(case)
    assert "重复" in str(exc.value)


def test_missing_sources_is_rejected() -> None:
    case = load_sample()
    case["sources"] = []
    with pytest.raises(CaseValidationError) as exc:
        build_draft(case)
    assert "sources" in str(exc.value)


def test_digest_is_stable() -> None:
    case = load_sample()
    assert sha256_value(case) == sha256_value(load_sample())
    assert len(draft()["input_sha256"]) == 64


def test_cli_intake_reports_conclusion(tmp_path: Path) -> None:
    out = tmp_path / "facts.json"
    result = runner.invoke(app, ["intake", "--input", str(SAMPLE_PATH), "--out", str(out)])
    assert result.exit_code == 0, result.output
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["status"] == "facts_ready"
    assert payload["hard_facts"]["conclusion"] == "修改后签"


def test_cli_intake_rejects_invalid_input(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    case = load_sample()
    case["commercial"]["payment_milestones"][0]["ratio_percent"] = 10
    bad.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "facts.json"
    result = runner.invoke(app, ["intake", "--input", str(bad), "--out", str(out)])
    assert result.exit_code == 2
    assert not out.exists()
