"""合同体检硬事实：条款完备清单、异常条款规则、风险计数与结论。"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

ARTIFACT_KIND = "条款风险批注与修订对照"
MODEL_TASK = "定位条款语义风险并提出有原文引用的谈判修订候选"
SEVERITIES = ("高", "中", "低")
SEVERITY_LABELS = {"高": "高风险", "中": "中风险", "低": "低风险"}
STATUS_LABELS = {"covered": "已覆盖", "weak": "仅提及", "missing": "未检出"}
OWNERS = ("我方", "对方", "我方律师")
CURRENCIES = {"CNY": "人民币", "USD": "美元", "EUR": "欧元"}

REQUIRED_FIELDS = (
    "case_id",
    "title",
    "contract_date",
    "matter",
    "commercial",
    "clauses",
    "documents",
    "sources",
)
MATTER_FIELDS = ("contract_type", "our_side", "counterparty", "our_role", "jurisdiction")
COMMERCIAL_NUMBERS = (
    "amount",
    "term_months",
    "payment_days",
    "acceptance_days",
    "warranty_months",
    "penalty_ratio_percent",
    "liability_cap_ratio_percent",
    "notice_days",
)

CHECKLIST: tuple[dict[str, Any], ...] = (
    {
        "item_id": "K01",
        "group": "主体与签署",
        "name": "合同主体信息",
        "weight": 3,
        "blocking": True,
        "signals": (("甲方", "乙方"), ("信用代码", "营业执照", "身份证号")),
    },
    {
        "item_id": "K02",
        "group": "主体与签署",
        "name": "签署与授权",
        "weight": 2,
        "blocking": False,
        "signals": (("签署", "签订"), ("授权", "盖章", "法定代表人")),
    },
    {
        "item_id": "K03",
        "group": "标的与交付",
        "name": "标的与数量",
        "weight": 3,
        "blocking": True,
        "signals": (("标的", "采购", "服务内容"), ("数量", "配置", "规格")),
    },
    {
        "item_id": "K04",
        "group": "标的与交付",
        "name": "交付时间与地点",
        "weight": 2,
        "blocking": False,
        "signals": (("交付",), ("交付至", "地点", "工厂", "现场")),
    },
    {
        "item_id": "K05",
        "group": "标的与交付",
        "name": "验收标准与期限",
        "weight": 3,
        "blocking": True,
        "signals": (("验收",), ("工作日", "日内", "期限"), ("技术指标", "标准", "附件")),
    },
    {
        "item_id": "K06",
        "group": "价格与支付",
        "name": "合同金额与含税口径",
        "weight": 3,
        "blocking": True,
        "signals": (("合同总价", "合同金额", "价款"), ("含税", "税率", "增值税")),
    },
    {
        "item_id": "K07",
        "group": "价格与支付",
        "name": "付款节点与条件",
        "weight": 3,
        "blocking": True,
        "signals": (("付款", "支付"), ("预付款", "进度款", "质保金", "尾款")),
    },
    {
        "item_id": "K08",
        "group": "价格与支付",
        "name": "发票与税率变动",
        "weight": 2,
        "blocking": False,
        "signals": (("发票",), ("税率", "税率调整", "税负")),
    },
    {
        "item_id": "K09",
        "group": "违约与责任",
        "name": "逾期交付违约责任",
        "weight": 3,
        "blocking": True,
        "signals": (("逾期", "迟延"), ("违约金", "赔偿")),
    },
    {
        "item_id": "K10",
        "group": "违约与责任",
        "name": "质量不符救济",
        "weight": 2,
        "blocking": False,
        "signals": (("不符合", "不合格", "质量"), ("整改", "退换", "减价", "退货")),
    },
    {
        "item_id": "K11",
        "group": "违约与责任",
        "name": "责任限额",
        "weight": 3,
        "blocking": True,
        "signals": (("责任限额", "赔偿上限", "累计不超过"), ("不超过", "上限", "限额")),
    },
    {
        "item_id": "K12",
        "group": "违约与责任",
        "name": "赔偿范围",
        "weight": 2,
        "blocking": False,
        "signals": (("赔偿范围", "损失赔偿", "赔偿"), ("间接损失", "直接损失", "可预见")),
    },
    {
        "item_id": "K13",
        "group": "变更与终止",
        "name": "变更程序",
        "weight": 2,
        "blocking": False,
        "signals": (("变更",), ("书面", "补充协议", "确认")),
    },
    {
        "item_id": "K14",
        "group": "变更与终止",
        "name": "解除条件",
        "weight": 3,
        "blocking": True,
        "signals": (("解除",), ("通知", "提前", "违约")),
    },
    {
        "item_id": "K15",
        "group": "变更与终止",
        "name": "期限与续约",
        "weight": 2,
        "blocking": False,
        "signals": (("有效期", "期限", "届满"), ("续约", "续签", "自动")),
    },
    {
        "item_id": "K16",
        "group": "保密与知识产权",
        "name": "保密义务与期限",
        "weight": 2,
        "blocking": False,
        "signals": (("保密",), ("商业秘密", "保密信息", "保密义务")),
    },
    {
        "item_id": "K17",
        "group": "保密与知识产权",
        "name": "知识产权归属",
        "weight": 3,
        "blocking": True,
        "signals": (("知识产权", "著作权", "成果"), ("归属", "所有", "许可")),
    },
    {
        "item_id": "K18",
        "group": "合规与争议",
        "name": "合规与反商业贿赂",
        "weight": 2,
        "blocking": False,
        "signals": (("合规", "廉洁", "反商业贿赂"), ("禁止", "不得", "承诺")),
    },
    {
        "item_id": "K19",
        "group": "合规与争议",
        "name": "不可抗力",
        "weight": 2,
        "blocking": False,
        "signals": (("不可抗力",), ("通知", "证明"), ("免责", "不承担责任")),
    },
    {
        "item_id": "K20",
        "group": "合规与争议",
        "name": "争议解决与管辖",
        "weight": 3,
        "blocking": True,
        "signals": (("争议", "纠纷"), ("法院", "仲裁")),
    },
    {
        "item_id": "K21",
        "group": "合规与争议",
        "name": "通知与送达",
        "weight": 2,
        "blocking": True,
        "signals": (("通知", "送达"), ("地址", "邮箱", "联系人")),
    },
)

RULE_BOOK: tuple[dict[str, str], ...] = (
    {"rule_id": "R01", "name": "付款期限", "basis": "资金占用与账期惯例"},
    {"rule_id": "R02", "name": "预付款比例", "basis": "预付款风险敞口"},
    {"rule_id": "R03", "name": "逾期违约金比例", "basis": "违约金调整规则"},
    {"rule_id": "R04", "name": "责任限额", "basis": "赔偿上限惯例"},
    {"rule_id": "R05", "name": "验收标准主观化", "basis": "验收可执行性"},
    {"rule_id": "R06", "name": "单方解除权", "basis": "解除权对等性"},
    {"rule_id": "R07", "name": "自动续约与通知期", "basis": "续约锁定风险"},
    {"rule_id": "R08", "name": "争议管辖", "basis": "管辖便利与对等"},
    {"rule_id": "R09", "name": "知识产权归属", "basis": "成果权属完整性"},
    {"rule_id": "R10", "name": "保密期限", "basis": "保密义务边界"},
    {"rule_id": "R11", "name": "不可抗力范围", "basis": "免责边界"},
    {"rule_id": "R12", "name": "无限责任与连带", "basis": "责任无限化"},
)

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d+(?:\.\d+)?)")
SPACE_RE = re.compile(r"\s+")


class CaseValidationError(ValueError):
    """输入缺失、越界或勾稽不闭合。"""


def sha256_value(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def squash(text: str) -> str:
    return SPACE_RE.sub("", text)


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CaseValidationError(f"{field} 必须是非空字符串")
    return value.strip()


def _number(value: Any, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CaseValidationError(f"{field} 必须是数字")
    number = float(value)
    if number < low or number > high:
        raise CaseValidationError(f"{field} 必须在 {low}-{high} 之间")
    return number


def validate_case(case: dict[str, Any]) -> None:
    for field in REQUIRED_FIELDS:
        if field not in case:
            raise CaseValidationError(f"缺少字段：{field}")
    for field in ("case_id", "title", "contract_date"):
        _text(case[field], field)
    matter = case["matter"]
    if not isinstance(matter, dict):
        raise CaseValidationError("matter 必须是对象")
    for field in MATTER_FIELDS:
        _text(matter.get(field), f"matter.{field}")
    commercial = case["commercial"]
    if not isinstance(commercial, dict):
        raise CaseValidationError("commercial 必须是对象")
    for field in COMMERCIAL_NUMBERS:
        low, high = (0.0, 1e12) if field == "amount" else (0.0, 1000.0)
        _number(commercial.get(field), f"commercial.{field}", low, high)
    _text(commercial.get("currency"), "commercial.currency")
    milestones = commercial.get("payment_milestones")
    if not isinstance(milestones, list) or not milestones:
        raise CaseValidationError("commercial.payment_milestones 必须是非空数组")
    ratio_sum = 0.0
    for index, milestone in enumerate(milestones):
        if not isinstance(milestone, dict):
            raise CaseValidationError(f"payment_milestones[{index}] 必须是对象")
        _text(milestone.get("name"), f"payment_milestones[{index}].name")
        ratio_sum += _number(
            milestone.get("ratio_percent"),
            f"payment_milestones[{index}].ratio_percent",
            0.0,
            100.0,
        )
        _number(milestone.get("days_after"), f"payment_milestones[{index}].days_after", 0, 1000)
    if abs(ratio_sum - 100.0) > 0.01:
        raise CaseValidationError(f"付款比例合计必须为 100%，实际 {ratio_sum:g}%")
    clauses = case["clauses"]
    if not isinstance(clauses, list) or not clauses:
        raise CaseValidationError("clauses 必须是非空数组")
    seen: set[str] = set()
    for index, clause in enumerate(clauses):
        if not isinstance(clause, dict):
            raise CaseValidationError(f"clauses[{index}] 必须是对象")
        clause_id = _text(clause.get("clause_id"), f"clauses[{index}].clause_id")
        if clause_id in seen:
            raise CaseValidationError(f"条款编号重复：{clause_id}")
        seen.add(clause_id)
        _text(clause.get("heading"), f"clauses[{index}].heading")
        _text(clause.get("text"), f"clauses[{index}].text")
    documents = case["documents"]
    if not isinstance(documents, list) or not documents:
        raise CaseValidationError("documents 必须是非空数组")
    for index, document in enumerate(documents):
        if not isinstance(document, dict):
            raise CaseValidationError(f"documents[{index}] 必须是对象")
        _text(document.get("doc_id"), f"documents[{index}].doc_id")
        _text(document.get("name"), f"documents[{index}].name")
        if not isinstance(document.get("required"), bool):
            raise CaseValidationError(f"documents[{index}].required 必须是布尔值")
        if not isinstance(document.get("present"), bool):
            raise CaseValidationError(f"documents[{index}].present 必须是布尔值")
    sources = case["sources"]
    if not isinstance(sources, list) or not sources:
        raise CaseValidationError("sources 必须是非空数组")
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise CaseValidationError(f"sources[{index}] 必须是对象")
        _text(source.get("name"), f"sources[{index}].name")
        _text(source.get("version"), f"sources[{index}].version")
