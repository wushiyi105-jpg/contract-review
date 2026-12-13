# 合同体检

做「风险体检」非「起草」。输入一份已经谈定的合同，程序先判条款是否齐、有没有异常条款、风险有多重，模型再在既定事实内写逐条批注、谈判要点和带原文引用的修订候选，产出「条款风险批注与修订对照」。

## 当前阶段

阶段 C（自检完成，v0.4.0）：21 项必备条款清单、12 条异常条款规则、风险计数与体检结论由程序算定；运行时模型必须先查只读工具（7 个，最多 5 步），再写逐条批注与修订候选；确认时重放工具观测并核对三段摘要；CLI 七命令（含 `agent`）、7 页 Web、BYOK、JSON / Markdown 导出。

## 核心模型任务

> 定位条款语义风险并提出有原文引用的谈判修订候选

模型只做四件事：写结论摘要、逐条风险后果、谈判要点、修订候选（含原文引用与修订理由）。等级、结论、金额、覆盖率不得改动；无模型、超时、非法输出或原文引用对不上时显式失败，不用规则代写。

## 硬事实

- 21 项必备条款：主体与签署、标的与交付、价格与支付、违约与责任、变更与终止、保密与知识产权、合规与争议。
- 12 条异常条款规则：付款期限、预付款比例、违约金比例、责任限额、验收主观化、单方解除、自动续约、争议管辖、知识产权归属、保密期限、不可抗力范围、无限责任。
- 付款比例合计必须为 100%，按比例折算的金额与合同总价偏差必须为 0。
- 风险得分只反映条目密度；体检结论三态为 可签 / 修改后签 / 不建议签。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 1) 只算事实，不调用模型
python -m contract_review intake --input examples/contract-review-case.json --out facts.json

# 2) 配置运行时模型后生成批注（OpenAI 兼容端点）
export LLM_BASE_URL=... LLM_MODEL=... LLM_API_KEY=...
python -m contract_review review --input examples/contract-review-case.json --out bundle.json

# 3) 可改写行动文本，改完重跑门禁
python -m contract_review review -i examples/contract-review-case.json -o bundle.json \
  --edit "A1=与对方律师核对高风险条目的责任分配与赔付上限"

# 4) 确认、查看、导出
python -m contract_review confirm -i examples/contract-review-case.json -b bundle.json -o record.json
python -m contract_review show --review-id <id>
python -m contract_review export --review-id <id> --format md --out review.md
python -m contract_review doctor
```

- CLI 退出码：2 输入无效、3 模型未配置、4 端点异常、5 输出未过门禁。
- Web：`GET /`、`/api/sample`、`/api/model-status`、`/healthz`；`POST /api/intake`、`/api/review`、`/api/review/edit`、`/api/confirm`；`GET /api/reviews/{id}` 与 `/export.json`、`/export.md`。
- 三步工作台：载入合同 → 生成批注并改行动 → 确认导出。

## 输入样例

`examples/contract-review-case.json` 是合成采购框架合同：18 条条款、5 份附件、2 个来源版本；条款覆盖 15/21，命中 8 条异常规则，风险条目 14 条（高 2、中 6、低 6），阻断项 4 条，结论「修改后签」。它不代表任何真实交易或当事人，请勿当作真实合同使用。

## 目录

```text
contract_review/
  domain/       analysis 常量与校验 / checks 清单与规则 / facts 事实与证据
                model 运行时调用与门禁 / engine 闭环 / render 渲染 / store 持久化
  iface/        Typer CLI / FastAPI Web
  templates/    三步工作台
examples/       合成合同
docs/           商用标准、AI 能力边界、构建状态
tests/          契约、门禁与端到端测试
```

## 开发边界

- Python 3.10+，双版本 CI（3.10 / 3.12）。
- 不在仓库内提交真实 Key；`.env.example` 只列变量名。
- 测试用本地合成 OpenAI 兼容端点，走真实 HTTP 调用与真实门禁，不把桩当语言模型。
- 商用标准见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

Caspian Rhodes · BurkhardKellie@outlook.com
