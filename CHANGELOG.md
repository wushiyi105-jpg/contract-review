# Changelog

## 0.4.0 - 2026-12-12

- 7 个只读工具（合同概况、风险条目、完备性条目、条款原文、候选、证据、口径来源），观测 SHA。
- tool-or-final 规划最多 5 步，final 前必须成功查工具；确认时重跑规划并重放每个成功工具观测。
- `run_agent_review` 四能力落位：judgement / explanation / generation / planning。
- BYOK 设置（`CONTRACT_REVIEW_DB`、Key 尾四位、探测/清除）、7 页 UI、CLI `agent`。
- 新增 `/api/agent`、`/api/stats`、`/api/records`、settings 端点；旧接口保留。
- 测试新增 agent 路径 4 例，共 35 passed。


## 0.2.0 - 2026-12-10

- 21 项必备条款清单：主信号限定范围，输出 已覆盖 / 仅提及 / 未检出。
- 12 条异常条款规则与风险计数、体检结论三态。
- 付款比例勾稽、附件缺口、证据授权（59 条证据、14 条风险条目）。
- 运行时模型四键输出与七类门禁：等级不下调、原文逐字引用、修订实质变化、数字回溯、行动覆盖、措辞拦截。
- 行动文本可改写并重跑门禁，改写留痕；三段摘要确认写入 SQLite，`(case_id, input_sha256)` 幂等。
- CLI 六命令、三步 Web 工作台、JSON / Markdown 导出（14 节）。
- 双版本 CI、wheel 外置安装与未配置模型显式失败、Web 冒烟、合成模型证据。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。
