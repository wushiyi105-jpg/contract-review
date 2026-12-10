"""把合同输入整理成可核对的硬事实、风险条目与证据。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contract_review.domain.analysis import (
    ARTIFACT_KIND,
    CHECKLIST,
    CURRENCIES,
    MODEL_TASK,
    RULE_BOOK,
    SEVERITY_LABELS,
    CaseValidationError,
    sha256_value,
    validate_case,
)
from contract_review.domain.checks import evaluate_checklist, evaluate_rules, score_risk

EXCERPT_LIMIT = 160


def load_case(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise CaseValidationError("案件根节点必须是 JSON 对象")
    return data


def canonical_digest(case: dict[str, Any]) -> str:
    return sha256_value(case)


def _clause_evidence(case: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for clause in case["clauses"]:
        excerpt = clause["text"].strip()
        if len(excerpt) > EXCERPT_LIMIT:
            excerpt = excerpt[:EXCERPT_LIMIT] + "…"
        rows.append(
            {
                "evidence_id": f"E-{clause['clause_id']}",
                "kind": "clause",
                "clause_id": clause["clause_id"],
                "locator": clause["clause_id"],
                "label": f"{clause['clause_id']} {clause['heading']}",
                "excerpt": excerpt,
            }
        )
    return rows


def _checklist_evidence(checklist: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in CHECKLIST:
        row = next(entry for entry in checklist if entry["item_id"] == item["item_id"])
        keywords = "、".join(keyword for group in item["signals"] for keyword in group)
        rows.append(
            {
                "evidence_id": f"E-{item['item_id']}",
                "kind": "checklist",
                "label": f"{item['item_id']} {item['name']}（{item['group']}）",
                "locator": f"清单 {item['item_id']}",
                "excerpt": f"判定状态 {row['status_label']}；识别信号 {keywords}",
            }
        )
    return rows


def _rule_evidence() -> list[dict[str, Any]]:
    return [
        {
            "evidence_id": f"E-{entry['rule_id']}",
            "kind": "rule_basis",
            "label": f"{entry['rule_id']} {entry['name']}",
            "locator": f"规则 {entry['rule_id']}",
            "excerpt": entry["basis"],
        }
        for entry in RULE_BOOK
    ]


def _commercial_evidence(case: dict[str, Any]) -> list[dict[str, Any]]:
    commercial = case["commercial"]
    milestones = "、".join(
        f"{item['name']} {item['ratio_percent']:g}%（{item['days_after']:g} 日）"
        for item in commercial["payment_milestones"]
    )
    fields = (
        ("金额", f"{commercial['amount']:,.2f} {commercial['currency']}"),
        ("付款节点", milestones),
        ("付款期限", f"{commercial['payment_days']:g} 日"),
        ("违约金上限", f"{commercial['penalty_ratio_percent']:g}%"),
        ("赔偿上限", f"{commercial['liability_cap_ratio_percent']:g}%"),
        ("续约通知期", f"{commercial['notice_days']:g} 日"),
        ("争议管辖", str(commercial.get("dispute_forum") or "未约定")),
        ("成果归属", str(commercial.get("ip_ownership") or "未约定")),
    )
    return [
        {
            "evidence_id": f"E-M-{index:02d}",
            "kind": "commercial",
            "label": f"商务口径 · {name}",
            "locator": f"商务口径 {name}",
            "excerpt": value,
        }
        for index, (name, value) in enumerate(fields, start=1)
    ]


def build_evidence(
    case: dict[str, Any],
    checklist: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return (
        _clause_evidence(case)
        + _checklist_evidence(checklist)
        + _rule_evidence()
        + _commercial_evidence(case)
    )


def _coverage_note(row: dict[str, Any], clause_count: int) -> str:
    if row["status"] == "missing":
        tail = "属必须补正项。" if row["blocking"] else "属建议补正项。"
        return (
            f"必备条款「{row['name']}」（{row['group']}）在 {clause_count} 条条款中未检出，{tail}"
        )
    tail = "仅命中部分要件。" if row["status"] == "weak" else "要件齐备。"
    ids = "、".join(row["clause_ids"])
    return (
        f"必备条款「{row['name']}」（{row['group']}）涉及条款 {ids}，{tail}"
    )


def _build_findings(
    checklist: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    clause_count: int,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for row in checklist:
        if row["status"] == "covered":
            continue
        blocking = bool(row["blocking"])
        findings.append(
            {
                "finding_id": f"F-{row['item_id']}",
                "kind": "coverage",
                "severity": row["severity"],
                "severity_label": SEVERITY_LABELS[row["severity"]],
                "title": f"必备条款 {row['item_id']} {row['name']}：{row['status_label']}",
                "item_id": row["item_id"],
                "rule_id": None,
                "group": row["group"],
                "blocking": blocking,
                "clause_ids": list(row["clause_ids"]),
                "requires_quote": bool(row["clause_ids"]),
                "baseline_note": _coverage_note(row, clause_count),
                "checklist_evidence_id": f"E-{row['item_id']}",
                "commercial_evidence_ids": [],
            }
        )
    for hit in rules:
        findings.append(
            {
                "finding_id": f"F-{hit['rule_id']}",
                "kind": "rule",
                "severity": hit["severity"],
                "severity_label": SEVERITY_LABELS[hit["severity"]],
                "title": f"{hit['rule_id']} {hit['name']}",
                "item_id": None,
                "rule_id": hit["rule_id"],
                "group": "异常条款",
                "blocking": hit["severity"] == "高",
                "clause_ids": list(hit["clause_ids"]),
                "requires_quote": bool(hit["clause_ids"]),
                "baseline_note": hit["message"],
                "checklist_evidence_id": None,
                "commercial_evidence_ids": [f"E-{hit['rule_id']}"],
            }
        )
    order = {severity: index for index, severity in enumerate(("高", "中", "低"))}
    findings.sort(key=lambda row: (order[row["severity"]], row["finding_id"]))
    return findings


def _allowed_evidence(finding: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    if finding["checklist_evidence_id"]:
        ids.append(finding["checklist_evidence_id"])
    ids.extend(finding["commercial_evidence_ids"])
    ids.extend(f"E-{clause_id}" for clause_id in finding["clause_ids"])
    return ids


def build_draft(case: dict[str, Any]) -> dict[str, Any]:
    validate_case(case)
    checklist = evaluate_checklist(case["clauses"])
    rules = evaluate_rules(case)
    coverage_ratio = round(
        sum(1 for row in checklist if row["status"] == "covered") / len(checklist),
        3,
    )
    findings = _build_findings(checklist, rules, len(case["clauses"]))
    risk = score_risk(findings, checklist, coverage_ratio)
    evidence = build_evidence(case, checklist)
    for finding in findings:
        finding["allowed_evidence_ids"] = _allowed_evidence(finding)

    commercial = case["commercial"]
    amount = float(commercial["amount"])
    milestone_sum = sum(
        amount * float(item["ratio_percent"]) / 100.0 for item in commercial["payment_milestones"]
    )
    document_gaps = [
        {
            "doc_id": document["doc_id"],
            "name": document["name"],
            "required": document["required"],
            "reason": "必需附件缺失" if document["required"] else "非必需附件缺失",
        }
        for document in case["documents"]
        if not document["present"]
    ]
    blocking_doc_ids = [
        gap["doc_id"] for gap in document_gaps if gap["required"]
    ]

    hard_facts: dict[str, Any] = {
        "case_id": case["case_id"].strip(),
        "title": case["title"].strip(),
        "synthetic": bool(case.get("synthetic")),
        "contract_date": case["contract_date"].strip(),
        "context": str(case.get("context") or "").strip(),
        "matter": {key: str(case["matter"][key]).strip() for key in case["matter"]},
        "commercial": {
            **{key: commercial[key] for key in commercial},
            "currency_label": CURRENCIES.get(
                str(commercial["currency"]), str(commercial["currency"])
            ),
        },
        "amounts": {
            "amount": round(amount, 2),
            "milestone_amount_sum": round(milestone_sum, 2),
            "milestone_gap": round(milestone_sum - amount, 2),
        },
        "coverage": {
            "total": len(checklist),
            "covered": sum(1 for row in checklist if row["status"] == "covered"),
            "weak": sum(1 for row in checklist if row["status"] == "weak"),
            "missing": sum(1 for row in checklist if row["status"] == "missing"),
            "ratio": coverage_ratio,
        },
        "checklist": checklist,
        "rules": rules,
        "findings": findings,
        "risk": risk,
        "conclusion": risk["conclusion"],
        "blocking_finding_ids": [row["finding_id"] for row in findings if row["blocking"]],
        "documents": [
            {
                "doc_id": document["doc_id"],
                "name": document["name"],
                "required": document["required"],
                "present": document["present"],
            }
            for document in case["documents"]
        ],
        "document_gaps": document_gaps,
        "blocking_document_ids": blocking_doc_ids,
        "clause_count": len(case["clauses"]),
        "counts": {
            "findings_total": len(findings),
            "high": risk["high"],
            "medium": risk["medium"],
            "low": risk["low"],
            "blocking": risk["blocking"],
            "coverage_missing": sum(1 for row in checklist if row["status"] == "missing"),
            "coverage_weak": sum(1 for row in checklist if row["status"] == "weak"),
            "documents_missing": len(document_gaps),
        },
    }

    source_refs = [
        {
            "name": source["name"].strip(),
            "version": source["version"].strip(),
            "effective_from": str(source.get("effective_from") or "").strip(),
            "note": str(source.get("note") or "").strip(),
        }
        for source in case["sources"]
    ]
    hard_facts["source_refs"] = source_refs

    model_input = {
        "case_id": hard_facts["case_id"],
        "title": hard_facts["title"],
        "synthetic": hard_facts["synthetic"],
        "matter": hard_facts["matter"],
        "commercial": hard_facts["commercial"],
        "amounts": hard_facts["amounts"],
        "coverage": hard_facts["coverage"],
        "checklist": [
            {
                "item_id": row["item_id"],
                "group": row["group"],
                "name": row["name"],
                "status": row["status"],
                "severity": row["severity"],
                "blocking": row["blocking"],
                "clause_ids": row["clause_ids"],
            }
            for row in checklist
        ],
        "rules_hit": [
            {
                "rule_id": hit["rule_id"],
                "name": hit["name"],
                "severity": hit["severity"],
                "clause_ids": hit["clause_ids"],
                "message": hit["message"],
                "numbers": hit["numbers"],
            }
            for hit in rules
        ],
        "findings": [
            {
                "finding_id": row["finding_id"],
                "kind": row["kind"],
                "title": row["title"],
                "severity": row["severity"],
                "blocking": row["blocking"],
                "clause_ids": row["clause_ids"],
                "requires_quote": row["requires_quote"],
                "baseline_note": row["baseline_note"],
                "evidence_ids": row["allowed_evidence_ids"],
            }
            for row in findings
        ],
        "clauses": [
            {
                "clause_id": clause["clause_id"],
                "heading": clause["heading"],
                "text": clause["text"],
            }
            for clause in case["clauses"]
        ],
        "document_gaps": document_gaps,
        "risk": risk,
        "conclusion": risk["conclusion"],
    }

    return {
        "case_id": hard_facts["case_id"],
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": canonical_digest(case),
        "hard_facts": hard_facts,
        "hard_facts_sha256": sha256_value(hard_facts),
        "model_input": model_input,
        "candidates": findings,
        "critical_candidate_ids": [row["finding_id"] for row in findings if row["blocking"]],
        "evidence": evidence,
        "source_refs": source_refs,
        "notice": (
            "条款清单、规则命中、风险计数与体检结论均由程序算定；"
            "模型只能在给定事实内写批注、修订对照与谈判要点，"
            "并须逐条引用原文，不得改动等级、结论或金额。"
        ),
    }
