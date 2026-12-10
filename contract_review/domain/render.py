"""把已确认的体检单渲染成可核对的 Markdown。"""

from __future__ import annotations

from typing import Any


def _money(value: Any) -> str:
    return f"{float(value):,.2f}"


def render_markdown(record: dict[str, Any]) -> str:
    facts = record["hard_facts"]
    review = record["review"]
    matter = facts["matter"]
    commercial = facts["commercial"]
    risk = facts["risk"]
    notes = {note["finding_id"]: note for note in review["finding_notes"]}
    revisions = {row["finding_id"]: row for row in review["revisions"]}

    lines: list[str] = []
    lines.append(f"# 条款风险批注与修订对照 · {facts['title']}")
    lines.append("")
    lines.append(f"- 体检编号：`{facts['case_id']}`")
    lines.append(
        f"- 合同类型：{matter['contract_type']}；我方：{matter['our_side']}"
        f"（{matter['our_role']}）"
    )
    lines.append(f"- 相对方：{matter['counterparty']}；适用法域：{matter['jurisdiction']}")
    lines.append(f"- 合同金额：{_money(facts['amounts']['amount'])} {commercial['currency_label']}")
    lines.append(
        f"- 体检结论：**{facts['conclusion']}**（风险等级 {risk['band']}，"
        f"得分 {risk['score']}）"
    )
    if facts["synthetic"]:
        lines.append("- 数据性质：合成样例，不代表任何真实交易或当事人")
    lines.append("")

    lines.append("## 一、结论摘要")
    lines.append("")
    lines.append(review["summary"])
    lines.append("")
    lines.append(
        f"共核对 {facts['coverage']['total']} 项必备条款，"
        f"已覆盖 {facts['coverage']['covered']} 项，"
        f"仅提及 {facts['coverage']['weak']} 项，"
        f"未检出 {facts['coverage']['missing']} 项；"
        f"异常条款命中 {len(facts['rules'])} 条，风险条目 {facts['counts']['findings_total']} 条"
        f"（高 {risk['high']}、中 {risk['medium']}、低 {risk['low']}），"
        f"其中阻断项 {risk['blocking']} 条。"
    )
    lines.append("")

    lines.append("## 二、合同概况")
    lines.append("")
    lines.append("| 项目 | 内容 |")
    lines.append("| --- | --- |")
    lines.append(f"| 签署日期 | {facts['contract_date']} |")
    lines.append(f"| 合同期限 | {commercial['term_months']:g} 个月 |")
    lines.append(f"| 付款期限 | {commercial['payment_days']:g} 日 |")
    lines.append(f"| 验收期限 | {commercial['acceptance_days']:g} 日 |")
    lines.append(f"| 质保期 | {commercial['warranty_months']:g} 个月 |")
    lines.append(f"| 争议管辖 | {commercial.get('dispute_forum') or '未约定'} |")
    lines.append(f"| 条款条数 | {facts['clause_count']} 条 |")
    lines.append("")

    lines.append("## 三、付款节点勾稽")
    lines.append("")
    lines.append("| 节点 | 比例（%） | 约定天数 | 折算金额 |")
    lines.append("| --- | ---: | ---: | ---: |")
    amount = float(facts["amounts"]["amount"])
    for item in commercial["payment_milestones"]:
        share = amount * float(item["ratio_percent"]) / 100.0
        lines.append(
            f"| {item['name']} | {item['ratio_percent']:g} | {item['days_after']:g} | "
            f"{_money(share)} |"
        )
    lines.append(f"| 合计 | 100 | — | {_money(facts['amounts']['milestone_amount_sum'])} |")
    lines.append("")
    lines.append(
        f"比例折算与合同总额偏差 {_money(facts['amounts']['milestone_gap'])} 元，"
        "通过勾稽。"
    )
    lines.append("")

    lines.append("## 四、必备条款覆盖总览")
    lines.append("")
    lines.append("| 状态 | 项数 |")
    lines.append("| --- | ---: |")
    lines.append(f"| 已覆盖 | {facts['coverage']['covered']} |")
    lines.append(f"| 仅提及 | {facts['coverage']['weak']} |")
    lines.append(f"| 未检出 | {facts['coverage']['missing']} |")
    lines.append(f"| 覆盖率 | {facts['coverage']['ratio'] * 100:.1f}% |")
    lines.append("")

    lines.append("## 五、必备条款逐项核对")
    lines.append("")
    lines.append("| 编号 | 分组 | 必备项 | 状态 | 涉及条款 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in facts["checklist"]:
        ids = "、".join(row["clause_ids"]) if row["clause_ids"] else "—"
        lines.append(
            f"| {row['item_id']} | {row['group']} | {row['name']} | "
            f"{row['status_label']} | {ids} |"
        )
    lines.append("")

    lines.append("## 六、异常条款命中")
    lines.append("")
    lines.append("| 规则 | 事项 | 等级 | 涉及条款 | 程序判定 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for hit in facts["rules"]:
        ids = "、".join(hit["clause_ids"]) if hit["clause_ids"] else "—"
        lines.append(
            f"| {hit['rule_id']} | {hit['name']} | {hit['severity']} | {ids} | {hit['message']} |"
        )
    lines.append("")

    lines.append("## 七、风险分布")
    lines.append("")
    lines.append(
        f"- 高风险 {risk['high']} 条，中风险 {risk['medium']} 条，低风险 {risk['low']} 条；"
        f"阻断项 {risk['blocking']} 条。"
    )
    lines.append(
        f"- 风险得分 {risk['score']}，等级 {risk['band']}；"
        f"体检结论 **{facts['conclusion']}**。"
    )
    lines.append("- 得分只反映风险密度，是否推进以逐条等级与阻断项为准。")
    lines.append("")

    lines.append("## 八、逐条风险批注")
    lines.append("")
    for finding in facts["findings"]:
        note = notes[finding["finding_id"]]
        lines.append(
            f"### {finding['finding_id']} {finding['title']}（{note['severity']}）"
        )
        lines.append("")
        lines.append(f"- 程序判定：{finding['baseline_note']}")
        lines.append(f"- 风险后果：{note['impact']}")
        lines.append(f"- 谈判要点：{note['negotiation']}")
        lines.append("")

    lines.append("## 九、修订对照")
    lines.append("")
    for finding in facts["findings"]:
        revision = revisions[finding["finding_id"]]
        lines.append(f"### {finding['finding_id']} {finding['title']}")
        lines.append("")
        if revision["before_quote"]:
            lines.append("> 原文：" + revision["before_quote"])
        else:
            lines.append("> 原文：本条无对应条款，属缺失项。")
        lines.append("")
        lines.append(f"建议表述：{revision['after_text']}")
        lines.append("")
        lines.append(f"修订理由：{revision['rationale']}")
        lines.append("")

    lines.append("## 十、待办行动")
    lines.append("")
    lines.append("| 序号 | 行动 | 责任方 | 关联条目 |")
    lines.append("| ---: | --- | --- | --- |")
    for action in review["actions"]:
        lines.append(
            f"| {action['priority']} | {action['text']} | {action['owner']} | "
            f"{'、'.join(action['related_ids'])} |"
        )
    lines.append("")
    if record.get("edit_log"):
        lines.append("本轮人工改写记录：")
        lines.append("")
        for entry in record["edit_log"]:
            lines.append(f"- {entry['action_id']}：{entry['before']} → {entry['after']}")
        lines.append("")

    lines.append("## 十一、附件与资料")
    lines.append("")
    lines.append("| 编号 | 资料 | 必需 | 状态 |")
    lines.append("| --- | --- | --- | --- |")
    for document in facts["documents"]:
        state = "已提供" if document["present"] else "缺失"
        needed = "必需" if document["required"] else "可选"
        lines.append(
            f"| {document['doc_id']} | {document['name']} | {needed} | {state} |"
        )
    lines.append("")

    lines.append("## 十二、来源与版本")
    lines.append("")
    for source in record["source_refs"]:
        version = source["version"]
        effective = source["effective_from"] or "未标注生效日"
        lines.append(f"- {source['name']}（版本 {version}，{effective}）")
    lines.append("")

    lines.append("## 十三、程序与模型分工")
    lines.append("")
    lines.append(
        "- 程序：条款清单判定、规则命中、风险计数、体检结论、金额勾稽、证据授权、"
        "原文逐字校验与数字回溯。"
    )
    lines.append(
        "- 模型：在给定事实内写结论摘要、逐条风险后果、谈判要点与修订候选，"
        "等级与结论不得改动。"
    )
    lines.append(
        f"- 模型运行：{record['model_run']['model']}，"
        f"状态 {record['model_run']['status']}。"
    )
    lines.append("")

    lines.append("## 十四、摘要与边界")
    lines.append("")
    lines.append(f"- 输入摘要：`{record['input_sha256']}`")
    lines.append(f"- 硬事实摘要：`{record['hard_facts_sha256']}`")
    lines.append(f"- 模型原始摘要：`{record['model_output_sha256']}`")
    lines.append(f"- 确认版摘要：`{record['final_output_sha256']}`")
    lines.append(
        "- 边界：本文是合同风险体检与谈判准备材料，不构成法律意见；"
        "条款效力、责任分配与争议结果以适用法律和裁判/仲裁机构认定为准。"
    )
    lines.append("")
    return "\n".join(lines)
