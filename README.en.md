# 合同体检

做「风险体检」非「起草」. This repository is an independent task tool for the "法务/合规" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 定位条款语义风险并提出有原文引用的谈判修订候选

Formal artifact: 条款风险批注与修订对照

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m contract_review intake --input examples/contract-review-case.json --out draft.json
uvicorn contract_review.iface.web:app --reload
```

## Author

Caspian Rhodes · GitHub @wuCaspian Rhodes105-jpg · BurkhardKellie@outlook.com
