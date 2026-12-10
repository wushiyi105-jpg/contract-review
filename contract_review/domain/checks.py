"""程序侧硬判断：条款完备性、异常条款规则、风险计数与体检结论。"""

from __future__ import annotations

from typing import Any

from contract_review.domain.analysis import (
    CHECKLIST,
    RULE_BOOK,
    STATUS_LABELS,
    CaseValidationError,
    squash,
)


def _corpus(clauses: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(clause["clause_id"], squash(clause["heading"] + clause["text"])) for clause in clauses]


def _hit_ids(corpus: list[tuple[str, str]], keywords: tuple[str, ...]) -> list[str]:
    hits: list[str] = []
    for clause_id, text in corpus:
        if any(keyword in text for keyword in keywords):
            if clause_id not in hits:
                hits.append(clause_id)
    return hits


def _all_hits(corpus: list[tuple[str, str]], keywords: tuple[str, ...]) -> list[str]:
    return _hit_ids(corpus, keywords)


def evaluate_checklist(clauses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """21 项必备条款：每组信号命中才算覆盖，只命中部分记为仅提及。"""
    corpus = _corpus(clauses)
    rows: list[dict[str, Any]] = []
    for item in CHECKLIST:
        groups = item["signals"]
        matched_groups = 0
        clause_ids: list[str] = []
        matched_terms: list[str] = []
        primary_ids = _hit_ids(corpus, groups[0])
        if not primary_ids:
            rows.append(
                {
                    "item_id": item["item_id"],
                    "group": item["group"],
                    "name": item["name"],
                    "weight": item["weight"],
                    "blocking": item["blocking"],
                    "status": "missing",
                    "status_label": STATUS_LABELS["missing"],
                    "severity": "中" if item["blocking"] else "低",
                    "clause_ids": [],
                    "matched_terms": [],
                    "matched_groups": 0,
                    "group_total": len(groups),
                }
            )
            continue
        clause_ids = list(primary_ids)
        scoped = [(cid, text) for cid, text in corpus if cid in primary_ids]
        for group in groups:
            found: list[str] = []
            for clause_id, text in scoped:
                for keyword in group:
                    if keyword in text:
                        found.append(clause_id)
                        if keyword not in matched_terms:
                            matched_terms.append(keyword)
            if found:
                matched_groups += 1
                for clause_id in found:
                    if clause_id not in clause_ids:
                        clause_ids.append(clause_id)
        if matched_groups == len(groups):
            status = "covered"
        else:
            status = "weak"
        if status == "covered":
            severity = None
        elif item["blocking"]:
            severity = "中"
        else:
            severity = "低"
        rows.append(
            {
                "item_id": item["item_id"],
                "group": item["group"],
                "name": item["name"],
                "weight": item["weight"],
                "blocking": item["blocking"],
                "status": status,
                "status_label": STATUS_LABELS[status],
                "severity": severity,
                "clause_ids": clause_ids,
                "matched_terms": matched_terms,
                "matched_groups": matched_groups,
                "group_total": len(groups),
            }
        )
    return rows


def _rule(rule_id: str) -> dict[str, str]:
    for entry in RULE_BOOK:
        if entry["rule_id"] == rule_id:
            return entry
    raise CaseValidationError(f"未知规则：{rule_id}")


def _finding_rule(rule_id: str, severity: str) -> dict[str, str]:
    entry = _rule(rule_id)
    return {
        "rule_id": rule_id,
        "name": entry["name"],
        "severity": severity,
        "basis": entry["basis"],
    }


def evaluate_rules(case: dict[str, Any]) -> list[dict[str, Any]]:
    """12 条异常条款规则；每条命中都给程序口径的事实句和涉及条款。"""
    commercial = case["commercial"]
    matter = case["matter"]
    corpus = _corpus(case["clauses"])
    hits: list[dict[str, Any]] = []

    days = float(commercial["payment_days"])
    if days > 90:
        hits.append(
            {
                **_finding_rule("R01", "高"),
                "clause_ids": _hit_ids(corpus, ("付款期限", "付款", "支付")),
                "numbers": {"付款期限（日）": days},
                "message": f"合同约定付款期限 {days:g} 日，超过 90 日的资金占用上限。",
            }
        )
    elif days > 60:
        hits.append(
            {
                **_finding_rule("R01", "中"),
                "clause_ids": _hit_ids(corpus, ("付款期限", "付款", "支付")),
                "numbers": {"付款期限（日）": days},
                "message": f"合同约定付款期限 {days:g} 日，介于 60 至 90 日之间，占用我方资金。",
            }
        )

    milestones = commercial["payment_milestones"]
    advance = float(milestones[0]["ratio_percent"])
    if advance >= 70:
        severity = "高"
    elif advance >= 50:
        severity = "中"
    else:
        severity = None
    if severity:
        hits.append(
            {
                **_finding_rule("R02", severity),
                "clause_ids": _hit_ids(corpus, ("预付款", "支付", "付款")),
                "numbers": {"首期付款比例（%）": advance, "首期名称": milestones[0]["name"]},
                "message": (
                    f"首期「{milestones[0]['name']}」占合同总价 {advance:g}%，"
                    "付款义务先于对方主要义务履行。"
                ),
            }
        )

    penalty = float(commercial["penalty_ratio_percent"])
    if penalty > 30:
        penalty_severity = "高"
    elif penalty > 20:
        penalty_severity = "中"
    elif penalty < 5:
        penalty_severity = "低"
    else:
        penalty_severity = None
    if penalty_severity:
        hits.append(
            {
                **_finding_rule("R03", penalty_severity),
                "clause_ids": _hit_ids(corpus, ("违约金", "逾期")),
                "numbers": {"违约金上限（%）": penalty},
                "message": (
                    f"逾期违约金累计上限为合同总价的 {penalty:g}%，"
                    "需核对与实际损失的匹配度。"
                ),
            }
        )

    cap = float(commercial["liability_cap_ratio_percent"])
    if cap < 30:
        cap_severity = "高"
    elif cap < 100:
        cap_severity = "中"
    else:
        cap_severity = None
    if cap_severity:
        hits.append(
            {
                **_finding_rule("R04", cap_severity),
                "clause_ids": _hit_ids(corpus, ("责任限额", "赔偿上限", "限额")),
                "numbers": {"赔偿上限（%）": cap},
                "message": f"商务口径的赔偿上限为合同总价的 {cap:g}%，低于合同额本身。",
            }
        )

    subjective = _hit_ids(
        corpus,
        ("满意", "视为验收合格", "自行决定", "无异议视为", "认可为准"),
    )
    if subjective:
        hits.append(
            {
                **_finding_rule("R05", "中"),
                "clause_ids": subjective,
                "numbers": {"主观验收条款数": len(subjective)},
                "message": "验收或确认标准依赖单方主观判断，缺少可量化指标。",
            }
        )

    one_sided = _hit_ids(
        corpus,
        ("有权随时解除", "无需承担违约责任", "无需承担任何责任", "单方解除"),
    )
    if one_sided:
        hits.append(
            {
                **_finding_rule("R06", "高"),
                "clause_ids": one_sided,
                "numbers": {"单方解除条款数": len(one_sided)},
                "message": "解除权只授予一方且附免责表述，双方权利义务不对等。",
            }
        )

    notice_days = float(commercial["notice_days"])
    if bool(commercial.get("auto_renew")) and notice_days < 60:
        hits.append(
            {
                **_finding_rule("R07", "中"),
                "clause_ids": _hit_ids(corpus, ("续约", "自动", "届满")),
                "numbers": {"续约通知期（日）": notice_days},
                "message": f"合同自动续约，异议通知期仅 {notice_days:g} 日，容易被被动锁定。",
            }
        )

    forum = str(commercial.get("dispute_forum") or "").strip()
    our_side = matter["our_side"]
    if not forum or "协商" in forum:
        hits.append(
            {
                **_finding_rule("R08", "高"),
                "clause_ids": _hit_ids(corpus, ("争议", "纠纷", "管辖")),
                "numbers": {"管辖约定": 0},
                "message": "争议解决方式未落到明确的法院或仲裁机构。",
            }
        )
    elif ("对方所在地" in forum or "乙方所在地" in forum) and our_side == "甲方":
        hits.append(
            {
                **_finding_rule("R08", "中"),
                "clause_ids": _hit_ids(corpus, ("争议", "纠纷", "管辖")),
                "numbers": {"管辖约定": 1},
                "message": f"约定由「{forum}」管辖，与我方所在地不一致。",
            }
        )

    ip_terms = str(commercial.get("ip_ownership") or "")
    if any(key in ip_terms for key in ("全部归对方", "全部归乙方", "归对方所有")):
        hits.append(
            {
                **_finding_rule("R09", "中"),
                "clause_ids": _hit_ids(corpus, ("知识产权", "成果", "著作权")),
                "numbers": {"成果归属": 0},
                "message": "定制成果的知识产权全部归对方，我方仅有使用许可。",
            }
        )

    secrecy = [
        clause_id
        for clause_id, text in corpus
        if "保密" in text and ("永久" in text or "无限期" in text)
    ]
    if secrecy:
        hits.append(
            {
                **_finding_rule("R10", "低"),
                "clause_ids": secrecy,
                "numbers": {"保密期限": 0},
                "message": "保密义务写成永久有效，未约定终止与例外情形。",
            }
        )

    force_majeure = [
        clause_id
        for clause_id, text in corpus
        if "不可抗力" in text
        and any(key in text for key in ("包括但不限于政策", "政策调整", "市场变化"))
    ]
    if force_majeure:
        hits.append(
            {
                **_finding_rule("R11", "低"),
                "clause_ids": force_majeure,
                "numbers": {"不可抗力范围": 0},
                "message": "不可抗力范围包含政策调整与市场变化，免责边界过宽。",
            }
        )

    unlimited = _hit_ids(
        corpus,
        ("无限连带", "承担全部损失", "不承担任何责任", "承担全部责任"),
    )
    if unlimited:
        hits.append(
            {
                **_finding_rule("R12", "高"),
                "clause_ids": unlimited,
                "numbers": {"无限责任条款数": len(unlimited)},
                "message": "存在无限责任或单向免责表述，责任边界不清。",
            }
        )

    order = {entry["rule_id"]: index for index, entry in enumerate(RULE_BOOK)}
    hits.sort(key=lambda hit: order[hit["rule_id"]])
    return hits


def score_risk(
    findings: list[dict[str, Any]],
    checklist: list[dict[str, Any]],
    coverage_ratio: float,
) -> dict[str, Any]:
    high = sum(1 for row in findings if row["severity"] == "高")
    medium = sum(1 for row in findings if row["severity"] == "中")
    low = sum(1 for row in findings if row["severity"] == "低")
    blocking = sum(1 for row in findings if row["blocking"])
    weak = sum(1 for row in checklist if row["status"] == "weak")
    score = high * 10 + medium * 5 + low * 1.5 + blocking * 3 + weak * 1
    score = round(min(100.0, score), 1)
    if score >= 75:
        band = "高"
    elif score >= 40:
        band = "中"
    else:
        band = "低"
    if high >= 3:
        conclusion = "不建议签"
    elif high >= 1 or medium >= 2 or blocking >= 1 or coverage_ratio < 0.85:
        conclusion = "修改后签"
    else:
        conclusion = "可签"
    return {
        "score": score,
        "band": band,
        "high": high,
        "medium": medium,
        "low": low,
        "blocking": blocking,
        "weak": weak,
        "conclusion": conclusion,
    }
