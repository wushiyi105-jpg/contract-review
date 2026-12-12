"""体检闭环：硬事实 → 模型批注 → 行动改写 → 确认保存 → 导出。"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from contract_review import __version__
from contract_review.domain.analysis import (
    ARTIFACT_KIND,
    MODEL_TASK,
    CaseValidationError,
    sha256_value,
)
from contract_review.domain.facts import build_draft, load_case
from contract_review.domain.model import (
    ModelConfigError,
    ModelOutputError,
    _endpoint,
    chat_json,
    model_config,
    model_status,
    planner_messages,
    run_model,
    validate_action_edits,
    validate_model_output,
)
from contract_review.domain.plan import (
    PlanError,
    explain_trace,
    plan_summary,
    run_plan,
    validate_plan,
)
from contract_review.domain.render import render_markdown
from contract_review.domain.store import ReviewStore
from contract_review.domain.tools import TOOL_STEP_LIMIT, TOOL_VERSION, ToolRegistry

Runner = Callable[[dict[str, Any]], tuple[dict[str, Any], dict[str, Any]]]


def canonical_digest(case: dict[str, Any]) -> str:
    return sha256_value(case)


def make_review_bundle(case: dict[str, Any]) -> dict[str, Any]:
    draft = build_draft(case)
    facts = draft["hard_facts"]
    return {
        "status": "facts_ready",
        "case_id": draft["case_id"],
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "hard_fact_summary": {
            "conclusion": facts["conclusion"],
            "risk_score": facts["risk"]["score"],
            "risk_band": facts["risk"]["band"],
            "coverage_ratio": facts["coverage"]["ratio"],
            "coverage_missing": facts["counts"]["coverage_missing"],
            "findings_total": facts["counts"]["findings_total"],
            "high": facts["counts"]["high"],
            "medium": facts["counts"]["medium"],
            "low": facts["counts"]["low"],
            "blocking_finding_ids": facts["blocking_finding_ids"],
        },
        "hard_facts": facts,
        "candidates": draft["candidates"],
        "critical_candidate_ids": draft["critical_candidate_ids"],
        "evidence": draft["evidence"],
        "source_refs": draft["source_refs"],
        "model_status": model_status(),
        "notice": draft["notice"],
    }


def review_case(case: dict[str, Any], runner: Runner | None = None) -> dict[str, Any]:
    draft = build_draft(case)
    runner = runner or run_model
    review, run = runner(draft)
    return {
        "status": "reviewed",
        "case_id": draft["case_id"],
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "model_output_sha256": sha256_value(review),
        "final_output_sha256": sha256_value(review),
        "edited": False,
        "action_edit_log": [],
        "hard_facts": draft["hard_facts"],
        "model_input": draft["model_input"],
        "model_output": json.loads(json.dumps(review, ensure_ascii=False)),
        "review": review,
        "model_run": run,
        "candidates": draft["candidates"],
        "critical_candidate_ids": draft["critical_candidate_ids"],
        "evidence": draft["evidence"],
        "source_refs": draft["source_refs"],
        "notice": draft["notice"],
    }



def request_host(config: dict[str, str]) -> str:
    from urllib.parse import urlparse

    return urlparse(_endpoint(config["base_url"])).netloc


def run_agent_review(case: dict[str, Any], decide: Any = None) -> dict[str, Any]:
    """Runtime model must query read-only tools before writing the risk memo."""
    draft = build_draft(case)
    if decide is None:
        config = model_config()

        def decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
            return chat_json(planner_messages(draft, state), config=config)

    else:
        config = {
            "model": "synthetic",
            "base_url": "http://127.0.0.1",
            "api_key": "",
            "timeout": 10,
        }

    review, trace = run_plan(draft, case, decide)
    summary = plan_summary(trace)
    summary["output_sha256"] = sha256_value(review)
    capabilities = {
        "judgement": {
            "where": "finding_notes 覆盖全部风险条目且等级等于程序基线，revisions 只引用允许条款",
            "evidence": "findings + checklist + critical_candidate_ids",
        },
        "explanation": {
            "where": "explanation 逐步说明查了哪个工具、看到什么、为何这样解释",
            "step_count": len(trace),
        },
        "generation": {
            "where": "summary + finding_notes + revisions + actions 中文成文",
            "points": len(review["revisions"]),
            "owners": sorted({action["owner"] for action in review["actions"]}),
        },
        "planning": {
            "where": "run_plan 的 tool-or-final 协议",
            "tool_version": TOOL_VERSION,
            "step_limit": TOOL_STEP_LIMIT,
            "tool_calls": summary["tool_calls"],
        },
    }
    probe_state = {"step": 1, "tools": ToolRegistry(draft, case).describe(), "trace": []}
    model_run = {
        "run_id": str(uuid.uuid4()),
        "provider": "openai-compatible",
        "model": config["model"],
        "host": request_host(config),
        "temperature": 0,
        "response_format": "json_object",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "request_sha256": sha256_value(planner_messages(draft, probe_state)),
        "output_sha256": summary["output_sha256"],
        "status": "validated",
        "decisions": len(trace),
    }
    return {
        "bundle_version": "0.3",
        "stage": "agent",
        "status": "review_ready",
        "case": copy.deepcopy(case),
        "draft": draft,
        "review": review,
        "model_output": copy.deepcopy(review),
        "explanation": explain_trace(trace),
        "plan": {"trace": trace, "summary": summary},
        "capabilities": capabilities,
        "model_run": model_run,
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "model_output_sha256": summary["output_sha256"],
        "edited": False,
        "notice": (
            "这是待确认的条款风险批注与修订对照草稿；修订文字可按谈判口径微调，"
            "仍需通过等级、原文引用、数字与措辞门禁后才能确认保存。"
        ),
    }

def apply_action_edits(bundle: dict[str, Any], edits: dict[str, str]) -> dict[str, Any]:
    if bundle.get("status") != "reviewed":
        raise CaseValidationError("只有已复核的体检单才能改写行动")
    draft = {
        "hard_facts": bundle["hard_facts"],
        "model_input": bundle["model_input"],
        "candidates": bundle["candidates"],
    }
    updated = validate_action_edits(edits, bundle["model_output"], draft)
    validate_model_output(updated, draft)
    log = list(bundle.get("action_edit_log") or [])
    before = {action["action_id"]: action["text"] for action in bundle["model_output"]["actions"]}
    for action_id, text in edits.items():
        log.append({"action_id": action_id, "before": before[action_id], "after": text.strip()})
    patched = json.loads(json.dumps(bundle, ensure_ascii=False))
    patched["review"] = updated
    patched["edited"] = True
    patched["action_edit_log"] = log
    patched["final_output_sha256"] = sha256_value(updated)
    return patched


def _resolve_confirm_id(bundle: dict[str, Any]) -> str:
    existing = bundle.get("review_id")
    if isinstance(existing, str) and existing:
        return existing
    return str(uuid.uuid4())


def confirm_bundle(
    case: dict[str, Any],
    bundle: dict[str, Any],
    store: ReviewStore | None = None,
) -> dict[str, Any]:
    draft = build_draft(case)
    if draft["input_sha256"] != bundle.get("input_sha256"):
        raise CaseValidationError("输入哈希不一致，合同内容在体检后被修改")
    if draft["hard_facts_sha256"] != bundle.get("hard_facts_sha256"):
        raise CaseValidationError("硬事实哈希不一致，体检基线在复核后被修改")
    run = bundle.get("model_run") or {}
    model_output = bundle.get("model_output")
    if not model_output:
        raise ModelOutputError("缺少模型原始输出，不能确认")
    if run.get("output_sha256") != sha256_value(model_output):
        raise ModelOutputError("模型输出哈希与调用记录不一致")
    final_review = bundle.get("review")
    validated = validate_model_output(final_review, draft)
    expected_final = sha256_value(validated)
    if bundle.get("final_output_sha256") not in (None, expected_final):
        raise ModelOutputError("确认版本哈希与内容不一致")

    plan_doc = bundle.get("plan")
    if bundle.get("stage") == "agent":
        if not isinstance(plan_doc, dict) or not isinstance(plan_doc.get("trace"), list):
            raise ModelOutputError("agent bundle must carry plan.trace")
        try:
            validate_plan(plan_doc["trace"], final_review, draft)
        except (PlanError, ModelOutputError) as exc:
            raise ModelOutputError(f"plan validation failed: {exc}") from exc
        summary = plan_doc.get("summary")
        if not isinstance(summary, dict) or summary.get("output_sha256") != sha256_value(
            model_output
        ):
            raise ModelOutputError("plan summary output_sha256 does not match review")
        if not isinstance(bundle.get("capabilities"), dict) or not bundle["capabilities"]:
            raise ModelOutputError("agent bundle must carry capabilities")
        registry = ToolRegistry(draft, case)
        for step in plan_doc["trace"]:
            if not isinstance(step, dict) or step.get("action") != "tool" or not step.get("ok"):
                continue
            try:
                replayed = registry.call(step["tool"], step["args"])
            except Exception as exc:  # noqa: BLE001
                raise ModelOutputError(f"plan tool replay failed: {exc}") from exc
            if replayed["observation_sha256"] != step.get("observation_sha256"):
                raise ModelOutputError(
                    "plan observation_sha256 does not match replayed tool result"
                )

    record = {
        "review_id": _resolve_confirm_id(bundle),
        "case_id": draft["case_id"],
        "status": "confirmed",
        "artifact_kind": ARTIFACT_KIND,
        "model_task": MODEL_TASK,
        "version": __version__,
        "input_sha256": draft["input_sha256"],
        "hard_facts_sha256": draft["hard_facts_sha256"],
        "model_output_sha256": run["output_sha256"],
        "final_output_sha256": expected_final,
        "edited": bool(bundle.get("edited")),
        "edit_log": list(bundle.get("action_edit_log") or []),
        "model_run": run,
        "review": validated,
        "model_output": model_output,
        "hard_facts": draft["hard_facts"],
        "candidates": bundle.get("candidates") or draft["candidates"],
        "critical_candidate_ids": bundle.get("critical_candidate_ids")
        or draft["critical_candidate_ids"],
        "evidence": bundle.get("evidence") or draft["evidence"],
        "source_refs": draft["source_refs"],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    store = store or ReviewStore()
    return store.save(record)


def export_record(record: dict[str, Any], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if fmt == "md":
        return render_markdown(record)
    raise CaseValidationError(f"未知导出格式：{fmt}")


__all__ = [
    "ModelConfigError",
    "ModelOutputError",
    "apply_action_edits",
    "canonical_digest",
    "confirm_bundle",
    "export_record",
    "load_case",
    "make_review_bundle",
    "review_case",
]
