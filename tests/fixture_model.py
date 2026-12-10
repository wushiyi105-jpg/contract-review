"""合成模型输出的公共构造器：测试与本地冒烟共用，不依赖 pytest。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "examples" / "contract-review-case.json"
PROMPT_PREFIX = "以下是程序算定的体检事实，请按系统要求输出 JSON：\n"

IMPACT = "该条风险会在履约争议中放大我方举证难度，并可能推高谈判成本与善后支出。"
NEGOTIATION = "先确认对方底线，再以对等义务换取调整空间，必要时以补充协议固定。"
AFTER_TEXT = (
    "双方应就本条另行签署书面补充约定，明确责任边界、处理时限与违约后果，"
    "避免单方解释空间。"
)
RATIONALE = "明确责任边界与处理时限，降低履约争议"
ACTION_TEXTS = (
    "与对方就高风险条目约定书面处理方案并留存确认记录",
    "补齐阻断条目所需的补充约定与附件材料",
    "把修订候选整理成谈判清单，逐条与对方确认",
    "由律师复核修订文本表述与责任分配",
)


def load_sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def quote_of(model_input: dict[str, Any], finding: dict[str, Any]) -> str | None:
    if not finding["requires_quote"]:
        return None
    clauses = {row["clause_id"]: row["text"] for row in model_input["clauses"]}
    return clauses[finding["clause_ids"][0]][:36]


def good_output(model_input: dict[str, Any]) -> dict[str, Any]:
    """按给定事实造一份能通过全部门禁的模型输出。"""
    findings = model_input["findings"]
    notes = [
        {
            "finding_id": row["finding_id"],
            "severity": row["severity"],
            "impact": IMPACT,
            "negotiation": NEGOTIATION,
        }
        for row in findings
    ]
    revisions = [
        {
            "finding_id": row["finding_id"],
            "before_quote": quote_of(model_input, row),
            "after_text": AFTER_TEXT,
            "rationale": RATIONALE,
        }
        for row in findings
    ]
    must = [row["finding_id"] for row in findings if row["severity"] == "高" or row["blocking"]]
    others = [row["finding_id"] for row in findings if row["finding_id"] not in must]
    groups: list[list[str]] = [must[index : index + 2] for index in range(0, len(must), 2)]
    if others:
        groups.append(others[:3])
    fallback = findings[0]["finding_id"]
    while len(groups) < 3:
        groups.append([fallback])
    actions = [
        {
            "action_id": f"A{index}",
            "text": ACTION_TEXTS[(index - 1) % len(ACTION_TEXTS)],
            "owner": ("我方", "我方律师", "对方")[(index - 1) % 3],
            "related_ids": group,
            "priority": index,
        }
        for index, group in enumerate(groups[:8], start=1)
    ]
    coverage = model_input["coverage"]
    risk = model_input["risk"]
    return {
        "summary": (
            f"本次体检核对 {coverage['total']} 项必备条款，"
            f"其中高风险 {risk['high']} 条、中风险 {risk['medium']} 条，"
            f"合同总价 1200000.00 元，结论为{model_input['conclusion']}，"
            "建议先处置高风险与阻断条目，再进入谈判与补充约定环节。"
        ),
        "finding_notes": notes,
        "revisions": revisions,
        "actions": actions,
    }
