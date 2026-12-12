"""运行时模型调用与输出门禁：等级、原文引用与结论都由程序把关。"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any

from contract_review.domain.analysis import (
    OWNERS,
    SEVERITIES,
    CaseValidationError,
    sha256_value,
    squash,
)

DEFAULT_TIMEOUT = 60.0
ENDPOINT_PATH = "/chat/completions"
REQUIRED_KEYS = {"summary", "finding_notes", "revisions", "actions"}
FINDING_NOTE_KEYS = {"finding_id", "severity", "impact", "negotiation"}
REVISION_KEYS = {"finding_id", "before_quote", "after_text", "rationale"}
ACTION_KEYS = {"action_id", "text", "owner", "related_ids", "priority"}

BANNED_PHRASES = (
    "无任何风险",
    "没有风险",
    "不存在风险",
    "可直接签",
    "可以放心签",
    "放心签",
    "保证胜诉",
    "一定能赢",
    "法院必然支持",
    "必然有效",
    "合同必然有效",
    "一定有效",
    "绝对安全",
    "已通过审查",
    "已审核通过",
    "审查通过",
    "法律意见",
    "包过",
    "代签",
    "伪造",
    "倒签",
    "私刻",
)

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?)")
THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")

SUMMARY_MIN, SUMMARY_MAX = 80, 500
IMPACT_MIN, IMPACT_MAX = 30, 160
NEGOTIATION_MIN, NEGOTIATION_MAX = 20, 120
AFTER_MIN, AFTER_MAX = 20, 300
RATIONALE_MIN, RATIONALE_MAX = 15, 90
ACTION_MIN, ACTION_MAX = 10, 90
ACTIONS_MIN, ACTIONS_MAX = 3, 8
QUOTE_MIN = 12


class ModelConfigError(RuntimeError):
    """运行时模型未配置或配置非法。"""


class ModelCallError(RuntimeError):
    """模型端点不可用或响应外壳异常。"""


class ModelOutputError(ValueError):
    """模型输出未通过门禁。"""


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ModelConfigError(f"环境变量 {name} 必须是数字") from exc
    if value <= 0:
        raise ModelConfigError(f"环境变量 {name} 必须大于 0")
    return value


def model_config() -> dict[str, Any]:
    base_url = (os.getenv("LLM_BASE_URL") or "").strip().rstrip("/")
    model = (os.getenv("LLM_MODEL") or "").strip()
    api_key = (os.getenv("LLM_API_KEY") or "").strip()
    pairs = (("LLM_BASE_URL", base_url), ("LLM_MODEL", model), ("LLM_API_KEY", api_key))
    missing = [name for name, value in pairs if not value]
    if missing:
        raise ModelConfigError(f"运行时模型未配置：缺少 {', '.join(missing)}")
    if not base_url.startswith(("http://", "https://")):
        raise ModelConfigError("LLM_BASE_URL 必须以 http:// 或 https:// 开头")
    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout": _float_env("LLM_TIMEOUT", DEFAULT_TIMEOUT),
    }


def model_status() -> dict[str, Any]:
    try:
        config = model_config()
    except ModelConfigError as exc:
        return {"configured": False, "model": None, "host": None, "reason": str(exc)}
    parsed = urllib.parse.urlparse(config["base_url"])
    return {
        "configured": True,
        "model": config["model"],
        "host": parsed.hostname,
        "reason": None,
    }


def _system_prompt() -> str:
    owners = "、".join(OWNERS)
    severities = "、".join(SEVERITIES)
    return (
        "你是一名合同风险审阅助手。程序已经完成条款完备清单、异常条款规则、"
        "风险计数与体检结论，你只能在给定事实内写批注与修订候选。\n"
        "任务：为每个风险条目写风险说明、谈判要点，并按需给出带原文引用的修订候选。\n"
        "硬性要求：\n"
        "1. 只输出一个 JSON 对象，键必须只有 summary、finding_notes、revisions、actions。\n"
        f"2. summary：{SUMMARY_MIN}-{SUMMARY_MAX} 字，说明条款覆盖、风险条目分布与体检结论，"
        "不得下法律结论。\n"
        f"3. finding_notes：逐条一条，覆盖全部风险条目，字段 finding_id、severity、impact、"
        f"negotiation；severity 必须原样照抄给定等级（{severities}），"
        f"impact {IMPACT_MIN}-{IMPACT_MAX} 字说明风险后果，"
        f"negotiation {NEGOTIATION_MIN}-{NEGOTIATION_MAX} 字说明谈判要点。\n"
        "4. revisions：逐条一条，覆盖全部风险条目，字段 finding_id、before_quote、"
        f"after_text、rationale；before_quote 必须是该条目涉及条款原文的逐字片段"
        f"（不少于 {QUOTE_MIN} 字），无原文可引的条目标为 null；"
        f"after_text {AFTER_MIN}-{AFTER_MAX} 字给出可谈判的替代或补充表述，"
        f"须与原文实质不同；rationale {RATIONALE_MIN}-{RATIONALE_MAX} 字说明修订理由。\n"
        f"5. actions：{ACTIONS_MIN}-{ACTIONS_MAX} 条，字段 action_id、text、owner、"
        f"related_ids、priority；owner 只能是 {owners}，text {ACTION_MIN}-{ACTION_MAX} 字，"
        "related_ids 必须引用给定 finding_id，priority 从 1 开始连续递增，"
        "全部高风险与阻断条目必须至少被一条 action 引用。\n"
        "6. 文中出现的任何数字都必须来自给定事实，不得自行推算新数字。\n"
        "7. 禁止承诺、越权与伪造表述：不得说没有风险、可直接签、已通过审查、"
        "保证胜诉或必然有效，不得建议代签、倒签或伪造文本。\n"
        "8. 输出仅供谈判准备，不构成法律意见。"
    )


def build_prompt(draft: dict[str, Any]) -> list[dict[str, str]]:
    payload = json.dumps(draft["model_input"], ensure_ascii=False, sort_keys=True)
    return [
        {"role": "system", "content": _system_prompt()},
        {
            "role": "user",
            "content": "以下是程序算定的体检事实，请按系统要求输出 JSON：\n" + payload,
        },
    ]


def _collect_numbers(value: Any, out: set[str]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(str(value))
        out.add(f"{float(value):.2f}")
        if float(value).is_integer():
            out.add(str(int(value)))
        return
    if isinstance(value, str):
        for match in NUMBER_RE.findall(value):
            out.add(match)
        return
    if isinstance(value, dict):
        for item in value.values():
            _collect_numbers(item, out)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_numbers(item, out)


def allowed_numbers(draft: dict[str, Any]) -> set[str]:
    """只收业务字段里的数字，摘要与哈希一律不进白名单。"""
    numbers: set[str] = set()
    _collect_numbers(draft["model_input"], numbers)
    return numbers


def _check_text(text: Any, field: str, low: int, high: int, numbers: set[str]) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ModelOutputError(f"{field} 必须是非空字符串")
    text = text.strip()
    size = len(text)
    if size < low or size > high:
        raise ModelOutputError(f"{field} 长度必须为 {low}-{high} 字，实际 {size} 字")
    for phrase in BANNED_PHRASES:
        if phrase in text:
            raise ModelOutputError(f"{field} 不能出现「{phrase}」这类表述")
    for token in NUMBER_RE.findall(THOUSANDS_RE.sub("", text)):
        if token not in numbers:
            raise ModelOutputError(f"{field} 出现事实中不存在的数字「{token}」")
    return text


def _expect_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ModelOutputError(f"{field} 必须是对象")
    return value


def _expect_list(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise ModelOutputError(f"{field} 必须是数组")
    return value


def _clause_texts(draft: dict[str, Any]) -> dict[str, str]:
    return {
        clause["clause_id"]: clause["text"] for clause in draft["model_input"]["clauses"]
    }


def _check_quote(
    finding: dict[str, Any],
    quote: Any,
    clause_texts: dict[str, str],
    numbers: set[str],
    label: str,
) -> str | None:
    if not finding["requires_quote"]:
        if quote not in (None, ""):
            raise ModelOutputError(f"{label}.before_quote 必须为 null：该条目无原文可引")
        return None
    if not isinstance(quote, str) or not quote.strip():
        raise ModelOutputError(f"{label}.before_quote 必须给出条款原文片段")
    quote = quote.strip()
    if len(squash(quote)) < QUOTE_MIN:
        raise ModelOutputError(f"{label}.before_quote 引文过短，至少 {QUOTE_MIN} 字")
    for phrase in BANNED_PHRASES:
        if phrase in quote:
            raise ModelOutputError(f"{label}.before_quote 不能出现「{phrase}」")
    for clause_id in finding["clause_ids"]:
        if squash(quote) in squash(clause_texts[clause_id]):
            return quote
    raise ModelOutputError(f"{label}.before_quote 不是该条目涉及条款的原文片段")


def validate_model_output(output: Any, draft: dict[str, Any]) -> dict[str, Any]:
    findings = draft["hard_facts"]["findings"]
    baseline = {row["finding_id"]: row for row in findings}
    clause_texts = _clause_texts(draft)
    numbers = allowed_numbers(draft)

    output = _expect_object(output, "模型输出")
    if set(output) != REQUIRED_KEYS:
        raise ModelOutputError(
            f"模型输出键必须只有 {sorted(REQUIRED_KEYS)}，实际 {sorted(output)}"
        )
    summary = _check_text(output["summary"], "summary", SUMMARY_MIN, SUMMARY_MAX, numbers)

    notes = _expect_list(output["finding_notes"], "finding_notes")
    if len(notes) != len(findings):
        raise ModelOutputError(f"finding_notes 应为 {len(findings)} 条，实际 {len(notes)} 条")
    seen: set[str] = set()
    normalized_notes: list[dict[str, str]] = []
    for index, entry in enumerate(notes):
        entry = _expect_object(entry, f"finding_notes[{index}]")
        if set(entry) != FINDING_NOTE_KEYS:
            raise ModelOutputError(
                f"finding_notes[{index}] 字段必须只有 {sorted(FINDING_NOTE_KEYS)}"
            )
        finding_id = entry["finding_id"]
        if finding_id not in baseline:
            raise ModelOutputError(f"finding_notes[{index}] 引用了不存在的条目 {finding_id}")
        if finding_id in seen:
            raise ModelOutputError(f"finding_notes[{index}] 重复说明条目 {finding_id}")
        seen.add(finding_id)
        expected = baseline[finding_id]["severity"]
        if entry["severity"] != expected:
            raise ModelOutputError(
                f"finding_notes[{index}] 的等级必须等于程序基线 {expected}，"
                f"实际 {entry['severity']}"
            )
        impact = _check_text(
            entry["impact"], f"finding_notes[{index}].impact", IMPACT_MIN, IMPACT_MAX, numbers
        )
        negotiation = _check_text(
            entry["negotiation"],
            f"finding_notes[{index}].negotiation",
            NEGOTIATION_MIN,
            NEGOTIATION_MAX,
            numbers,
        )
        normalized_notes.append(
            {
                "finding_id": finding_id,
                "severity": entry["severity"],
                "impact": impact,
                "negotiation": negotiation,
            }
        )

    revisions = _expect_list(output["revisions"], "revisions")
    if len(revisions) != len(findings):
        raise ModelOutputError(f"revisions 应为 {len(findings)} 条，实际 {len(revisions)} 条")
    seen_revisions: set[str] = set()
    normalized_revisions: list[dict[str, Any]] = []
    for index, entry in enumerate(revisions):
        entry = _expect_object(entry, f"revisions[{index}]")
        if set(entry) != REVISION_KEYS:
            raise ModelOutputError(f"revisions[{index}] 字段必须只有 {sorted(REVISION_KEYS)}")
        finding_id = entry["finding_id"]
        if finding_id not in baseline:
            raise ModelOutputError(f"revisions[{index}] 引用了不存在的条目 {finding_id}")
        if finding_id in seen_revisions:
            raise ModelOutputError(f"revisions[{index}] 重复修订条目 {finding_id}")
        seen_revisions.add(finding_id)
        quote = _check_quote(
            baseline[finding_id],
            entry["before_quote"],
            clause_texts,
            numbers,
            f"revisions[{index}]",
        )
        after = _check_text(
            entry["after_text"], f"revisions[{index}].after_text", AFTER_MIN, AFTER_MAX, numbers
        )
        if quote is not None and squash(after) == squash(quote):
            raise ModelOutputError(f"revisions[{index}].after_text 与原文相同，未构成修订")
        rationale = _check_text(
            entry["rationale"],
            f"revisions[{index}].rationale",
            RATIONALE_MIN,
            RATIONALE_MAX,
            numbers,
        )
        normalized_revisions.append(
            {
                "finding_id": finding_id,
                "before_quote": quote,
                "after_text": after,
                "rationale": rationale,
            }
        )

    known_ids = set(baseline)
    actions = _expect_list(output["actions"], "actions")
    if not ACTIONS_MIN <= len(actions) <= ACTIONS_MAX:
        raise ModelOutputError(
            f"actions 必须为 {ACTIONS_MIN}-{ACTIONS_MAX} 条，实际 {len(actions)} 条"
        )
    normalized_actions: list[dict[str, Any]] = []
    seen_actions: set[str] = set()
    for index, entry in enumerate(actions, start=1):
        entry = _expect_object(entry, f"actions[{index}]")
        if set(entry) != ACTION_KEYS:
            raise ModelOutputError(f"actions[{index}] 字段必须只有 {sorted(ACTION_KEYS)}")
        action_id = entry["action_id"]
        if not isinstance(action_id, str) or not action_id.strip():
            raise ModelOutputError(f"actions[{index}].action_id 必须是非空字符串")
        if action_id in seen_actions:
            raise ModelOutputError(f"actions[{index}].action_id 重复：{action_id}")
        seen_actions.add(action_id)
        if entry["priority"] != index:
            raise ModelOutputError(f"actions[{index}].priority 必须是连续的 {index}")
        owner = entry["owner"]
        if owner not in OWNERS:
            raise ModelOutputError(f"actions[{index}].owner 必须在 {'/'.join(OWNERS)} 之中")
        related = entry["related_ids"]
        if not isinstance(related, list) or not related:
            raise ModelOutputError(f"actions[{index}].related_ids 必须是非空数组")
        for ref in related:
            if ref not in known_ids:
                raise ModelOutputError(f"actions[{index}].related_ids 引用了未知编号 {ref}")
        text = _check_text(entry["text"], f"actions[{index}].text", ACTION_MIN, ACTION_MAX, numbers)
        normalized_actions.append(
            {
                "action_id": action_id,
                "text": text,
                "owner": owner,
                "related_ids": list(related),
                "priority": index,
            }
        )

    referenced = {ref for action in normalized_actions for ref in action["related_ids"]}
    must_cover = [
        row["finding_id"]
        for row in findings
        if row["severity"] == "高" or row["blocking"]
    ]
    missing = [finding_id for finding_id in must_cover if finding_id not in referenced]
    if missing:
        raise ModelOutputError(f"高风险或阻断条目未被任何行动覆盖：{', '.join(missing)}")

    return {
        "summary": summary,
        "finding_notes": normalized_notes,
        "revisions": normalized_revisions,
        "actions": normalized_actions,
    }


def _parse_content(raw: str) -> Any:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[: -3]
        text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"模型输出不是合法 JSON：{exc}") from exc


def run_model(draft: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    config = model_config()
    prompt = build_prompt(draft)
    body = {
        "model": config["model"],
        "messages": prompt,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    url = config["base_url"] + ENDPOINT_PATH
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config['api_key']}",
        },
        method="POST",
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=config["timeout"]) as response:  # noqa: S310
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise ModelCallError(f"模型端点返回 HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelCallError(f"模型端点不可用：{exc}") from exc
    elapsed_ms = int((time.monotonic() - started) * 1000)

    try:
        envelope = json.loads(raw)
        content = envelope["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ModelCallError("模型响应外壳异常，缺少 choices[0].message.content") from exc
    if not isinstance(content, str):
        raise ModelCallError("模型响应 content 不是字符串")

    parsed = _parse_content(content)
    review = validate_model_output(parsed, draft)
    run = {
        "run_id": str(uuid.uuid4()),
        "provider": "openai-compatible",
        "model": config["model"],
        "host": urllib.parse.urlparse(config["base_url"]).hostname,
        "endpoint_path": ENDPOINT_PATH,
        "temperature": 0,
        "response_format": "json_object",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_ms": elapsed_ms,
        "request_sha256": sha256_value(prompt),
        "output_sha256": sha256_value(review),
        "status": "validated",
    }
    return review, run


def validate_action_edits(
    edits: dict[str, str],
    review: dict[str, Any],
    draft: dict[str, Any],
) -> dict[str, Any]:
    """只允许改写 action.text，改完必须重跑同一套门禁。"""
    if not edits:
        raise CaseValidationError("没有可应用的改写")
    known = {action["action_id"]: action for action in review["actions"]}
    unknown = [key for key in edits if key not in known]
    if unknown:
        raise CaseValidationError(f"未知的行动编号：{', '.join(sorted(unknown))}")
    patched = json.loads(json.dumps(review, ensure_ascii=False))
    for action in patched["actions"]:
        if action["action_id"] in edits:
            action["text"] = edits[action["action_id"]]
    return validate_model_output(patched, draft)


PLANNER_SYSTEM = (
    "你是合同条款体检的规划器。每一轮只能输出一个 JSON 决策："
    '{"action":"tool","tool":"工具名","args":{...},"reason":"为什么查"} 或 '
    '{"action":"final","output":{...},"reason":"为什么可收口"}。'
    "只读工具返回程序已算好的硬事实、条款、证据与来源，不得改写事实、不得下调等级、不得新增风险条目。"
    "最多 5 轮；给出 final 前必须至少成功调用一次工具；工具报错时改查其他工具。"
    "final 的 output 必须严格符合：summary（30-260 字）、finding_notes（每个 finding 一条，"
    "severity 等于程序等级，impact 引用风险后果，negotiation 给谈判方向）、"
    "revisions（每个 finding 一条，before_quote 必须是该 finding 允许条款原文的连续片段，"
    "after_text 不得与原文相同，rationale 解释改动）、"
    "actions（3-6 条，owner 只能是甲方/乙方/双方/法务，"
    "related_ids 含对应 finding_id 或 K 编号，priority 从 1 连续）。"
    "禁止承诺法律结果、禁止伪造法条；数字逐字来自事实。只输出 JSON。"
)


def _endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base if base.endswith("/chat/completions") else f"{base}/chat/completions"


def chat_json(
    messages: list[dict[str, str]],
    *,
    config: dict[str, str] | None = None,
    retries: int = 0,
) -> dict[str, Any]:
    """One JSON chat call shared by planner and probe."""
    config = config or model_config()
    payload = {
        "model": config["model"],
        "messages": messages,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if config["api_key"]:
        headers["Authorization"] = f"Bearer {config['api_key']}"
    endpoint = _endpoint(config["base_url"])
    attempts = retries + 1
    for attempt in range(attempts):
        request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=float(config["timeout"])) as response:
                raw = response.read()
            break
        except urllib.error.HTTPError as exc:
            raise ModelCallError(f"模型接口返回 HTTP 错误：{exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt + 1 >= attempts:
                raise ModelCallError(f"模型接口网络错误：{exc}") from exc
            time.sleep(0.5 * (attempt + 1))
    try:
        envelope = json.loads(raw.decode("utf-8"))
        content = envelope["choices"][0]["message"]["content"]
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        raise ModelCallError("模型响应外壳不合法") from exc
    if not isinstance(content, str):
        raise ModelCallError("模型消息体必须是 JSON 字符串")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"模型输出不是合法 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise ModelOutputError("模型输出必须是 JSON 对象")
    return parsed


def probe_model() -> dict[str, Any]:
    config = model_config()
    started = time.monotonic()
    try:
        chat_json(
            [{"role": "user", "content": "只回复 {\"status\":\"ok\"} 的 JSON。"}],
            config=config,
        )
    except (ModelCallError, ModelOutputError) as exc:
        return {"status": "failed", "detail": str(exc), "model": config["model"]}
    return {
        "status": "ok",
        "model": config["model"],
        "host": urllib.parse.urlparse(config["base_url"]).netloc,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }


def _trace_view(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    view = []
    for item in trace[-4:]:
        observation = item.get("observation")
        if isinstance(observation, dict):
            text = json.dumps(observation, ensure_ascii=False, separators=(",", ":"))
            if len(text) > 1600:
                observation = {"truncated": text[:1600]}
        view.append(
            {
                "step": item.get("step"),
                "action": item.get("action"),
                "tool": item.get("tool"),
                "args": item.get("args"),
                "reason": item.get("reason"),
                "ok": item.get("ok"),
                "error": item.get("error"),
                "observation": observation,
                "observation_sha256": item.get("observation_sha256"),
            }
        )
    return view


def planner_messages(draft: dict[str, Any], state: dict[str, Any]) -> list[dict[str, str]]:
    payload = {
        "task": draft["model_task"],
        "artifact_kind": draft["artifact_kind"],
        "counts": draft["hard_facts"]["counts"],
        "risk": draft["hard_facts"]["risk"],
        "coverage_missing_items": [
            item["item_id"]
            for item in draft["hard_facts"]["checklist"]
            if item["status"] != "covered"
        ],
        "findings": [
            {
                "finding_id": item["finding_id"],
                "severity": item["severity"],
                "title": item["title"],
                "blocking": item["blocking"],
                "clause_ids": item.get("clause_ids", []),
            }
            for item in draft["hard_facts"]["findings"]
        ],
        "candidates": draft["candidates"],
        "critical_candidate_ids": draft["critical_candidate_ids"],
        "step": state["step"],
        "tools": state["tools"],
        "trace": _trace_view(state["trace"]),
    }
    return [
        {"role": "system", "content": PLANNER_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
