"""FastAPI 工作台：三步完成合同体检。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from contract_review import __version__
from contract_review.domain.analysis import CaseValidationError
from contract_review.domain.engine import (
    ModelConfigError,
    ModelOutputError,
    apply_action_edits,
    confirm_bundle,
    export_record,
    make_review_bundle,
    review_case,
)
from contract_review.domain.model import ModelCallError, model_status
from contract_review.domain.store import ReviewStore

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT.parent / "examples" / "contract-review-case.json"

app = FastAPI(title="合同体检", version=__version__)
templates = Jinja2Templates(directory=str(ROOT / "templates"))
JSON_BODY = Body(...)


def _sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "合同体检",
            "difference": "做「风险体检」非「起草」",
            "model_task": "定位条款语义风险并提出有原文引用的谈判修订候选",
            "artifact": "条款风险批注与修订对照",
            "version": __version__,
        },
    )


@app.get("/api/sample")
def sample() -> dict[str, Any]:
    return _sample()


@app.get("/api/model-status")
def api_model_status() -> dict[str, Any]:
    return model_status()


@app.post("/api/intake")
def api_intake(case: dict[str, Any] = JSON_BODY) -> dict[str, Any]:
    try:
        return make_review_bundle(case)
    except CaseValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/review")
def api_review(payload: dict[str, Any] = JSON_BODY) -> dict[str, Any]:
    case = payload.get("case") if isinstance(payload.get("case"), dict) else payload
    try:
        bundle = review_case(case)
    except ModelConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ModelOutputError, CaseValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return bundle


@app.post("/api/review/edit")
def api_review_edit(payload: dict[str, Any] = JSON_BODY) -> dict[str, Any]:
    bundle = payload.get("bundle")
    edits = payload.get("edits")
    if not isinstance(bundle, dict) or not isinstance(edits, dict):
        raise HTTPException(status_code=422, detail="需要 bundle 对象与 edits 对象")
    try:
        return apply_action_edits(bundle, {str(k): str(v) for k, v in edits.items()})
    except (ModelOutputError, CaseValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/confirm")
def api_confirm(payload: dict[str, Any] = JSON_BODY) -> dict[str, Any]:
    case = payload.get("case")
    bundle = payload.get("bundle")
    if not isinstance(case, dict) or not isinstance(bundle, dict):
        raise HTTPException(status_code=422, detail="需要 case 与 bundle")
    try:
        return confirm_bundle(case, bundle, ReviewStore())
    except (ModelOutputError, CaseValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/reviews/{review_id}")
def api_review_get(review_id: str) -> dict[str, Any]:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="未找到体检单")
    return record


@app.get("/api/reviews/{review_id}/export.json", response_class=PlainTextResponse)
def api_export_json(review_id: str) -> PlainTextResponse:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="未找到体检单")
    return PlainTextResponse(export_record(record, "json"), media_type="application/json")


@app.get("/api/reviews/{review_id}/export.md", response_class=PlainTextResponse)
def api_export_md(review_id: str) -> PlainTextResponse:
    record = ReviewStore().get(review_id)
    if not record:
        raise HTTPException(status_code=404, detail="未找到体检单")
    return PlainTextResponse(export_record(record, "md"), media_type="text/markdown")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
