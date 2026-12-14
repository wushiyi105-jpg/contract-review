"""Read-only tools over deterministic contract findings, clauses and evidence."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from typing import Any

TOOL_VERSION = "1.0"
TOOL_STEP_LIMIT = 5


class ToolError(ValueError):
    """A tool name, argument or selection is invalid."""


class ToolNotFoundError(ToolError):
    """The requested tool is not registered."""


class ToolArgumentError(ToolError):
    """The arguments do not match the tool contract."""


def _sha(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _require_str(args: dict[str, Any], key: str) -> str:
    if key not in args:
        raise ToolArgumentError(f"missing argument: {key}")
    value = args[key]
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"argument {key} must be a non-empty string")
    return value.strip()


def _require_one(args: dict[str, Any], keys: tuple[str, ...]) -> None:
    extra = [key for key in args if key not in keys]
    if extra:
        raise ToolArgumentError(f"unexpected arguments: {sorted(extra)}")


class ToolRegistry:
    def __init__(self, draft: dict[str, Any], case: dict[str, Any]) -> None:
        self.draft = draft
        self.case = case
        self.facts = draft["hard_facts"]
        self._tools: dict[str, tuple[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
            "contract_profile": (
                "合同概况：案号、标题、合同类型、我方角色、相对方、金额、期限、风险分与覆盖缺口数",
                self._contract_profile,
            ),
            "finding_detail": (
                "按 F 编号读取风险条目：类型、等级、标题、规则、分组、是否阻断、基线说明与允许证据",
                self._finding_detail,
            ),
            "checklist_item": (
                "按 K 编号读取 21 项完备性条目的分组、权重、状态、等级与关联条款",
                self._checklist_item,
            ),
            "clause_text": (
                "按 C 编号读取条款标题与原文",
                self._clause_text,
            ),
            "candidate_detail": (
                "按候选编号读取风险分档、允许证据与条款",
                self._candidate_detail,
            ),
            "evidence_lookup": (
                "按 E 编号读取证据类型、引用对象、定位与原文摘录",
                self._evidence_lookup,
            ),
            "source_lookup": (
                "按 S 序号读取口径来源名称、版本与生效日",
                self._source_lookup,
            ),
        }

    @property
    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "description": desc}
            for name, (desc, _) in sorted(self._tools.items())
        ]

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise ToolNotFoundError(f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            raise ToolArgumentError("arguments must be an object")
        _, handler = self._tools[name]
        observation = handler(args)
        return {
            "tool": name,
            "args": copy.deepcopy(args),
            "observation": copy.deepcopy(observation),
            "observation_sha256": _sha(observation),
        }

    def _contract_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        _require_one(args, ())
        facts = self.facts
        return {
            "case_id": facts["case_id"],
            "title": facts["title"],
            "contract_date": facts["contract_date"],
            "synthetic": facts["synthetic"],
            "matter": facts["matter"],
            "amount": facts["commercial"]["amount"],
            "currency": facts["commercial"]["currency"],
            "term_months": facts["commercial"]["term_months"],
            "risk": facts["risk"],
            "counts": facts["counts"],
            "critical_candidate_ids": self.draft["critical_candidate_ids"],
            "candidate_count": len(self.draft["candidates"]),
            "source_count": len(facts["source_refs"]),
        }

    def _finding_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        finding_id = _require_str(args, "finding_id")
        _require_one(args, ("finding_id",))
        for item in self.facts["findings"]:
            if item["finding_id"] == finding_id:
                return {
                    "finding_id": item["finding_id"],
                    "kind": item["kind"],
                    "severity": item["severity"],
                    "severity_label": item["severity_label"],
                    "title": item["title"],
                    "rule_id": item.get("rule_id"),
                    "group": item.get("group"),
                    "blocking": item["blocking"],
                    "clause_ids": item.get("clause_ids", []),
                    "requires_quote": item.get("requires_quote", False),
                    "baseline_note": item.get("baseline_note", ""),
                    "allowed_evidence_ids": item.get("allowed_evidence_ids", []),
                }
        raise ToolArgumentError(f"unknown finding: {finding_id}")

    def _checklist_item(self, args: dict[str, Any]) -> dict[str, Any]:
        item_id = _require_str(args, "item_id")
        _require_one(args, ("item_id",))
        for item in self.facts["checklist"]:
            if item["item_id"] == item_id:
                return {
                    "item_id": item["item_id"],
                    "group": item["group"],
                    "name": item["name"],
                    "weight": item["weight"],
                    "blocking": item["blocking"],
                    "status": item["status"],
                    "status_label": item["status_label"],
                    "severity": item["severity"],
                    "clause_ids": item["clause_ids"],
                }
        raise ToolArgumentError(f"unknown checklist item: {item_id}")

    def _clause_text(self, args: dict[str, Any]) -> dict[str, Any]:
        clause_id = _require_str(args, "clause_id")
        _require_one(args, ("clause_id",))
        for item in self.case.get("clauses", []):
            if item.get("clause_id") == clause_id:
                return {
                    "clause_id": clause_id,
                    "title": item.get("title", ""),
                    "text": item.get("text", ""),
                }
        raise ToolArgumentError(f"unknown clause: {clause_id}")

    def _candidate_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        candidate_id = _require_str(args, "candidate_id")
        _require_one(args, ("candidate_id",))
        for item in self.draft["candidates"]:
            if item["finding_id"] == candidate_id:
                return {
                    "candidate_id": item["finding_id"],
                    "kind": item["kind"],
                    "severity": item["severity"],
                    "title": item["title"],
                    "rule_id": item.get("rule_id"),
                    "item_id": item.get("item_id"),
                    "blocking": item["blocking"],
                    "clause_ids": item.get("clause_ids", []),
                    "allowed_evidence_ids": item.get("allowed_evidence_ids", []),
                }
        raise ToolArgumentError(f"candidate not triggered or unknown: {candidate_id}")

    def _evidence_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        evidence_id = _require_str(args, "evidence_id")
        _require_one(args, ("evidence_id",))
        for item in self.draft["evidence"]:
            if item["evidence_id"] == evidence_id:
                return dict(item)
        raise ToolArgumentError(f"unknown evidence id: {evidence_id}")

    def _source_lookup(self, args: dict[str, Any]) -> dict[str, Any]:
        index = _require_str(args, "source_id")
        _require_one(args, ("source_id",))
        if not index.startswith("S") or not index[1:].isdigit():
            raise ToolArgumentError("source_id must look like S1")
        position = int(index[1:]) - 1
        sources = self.facts["source_refs"]
        if position < 0 or position >= len(sources):
            raise ToolArgumentError(f"unknown source: {index}")
        source = sources[position]
        return {"source_id": index, **source}
