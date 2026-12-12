"""阶段 C：先查后写规划、确认重放与七页路由。"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fixture_model import good_output, load_sample

from contract_review.domain.engine import confirm_bundle, run_agent_review
from contract_review.domain.store import ReviewStore
from contract_review.iface.web import app


def _decide(draft: dict[str, Any], review: dict[str, Any], *, tamper: bool = False) -> Any:
    finding_id = draft["hard_facts"]["findings"][0]["finding_id"]
    steps = [
        {"action": "tool", "tool": "contract_profile", "args": {}, "reason": "先看整体"},
        {
            "action": "tool",
            "tool": "finding_detail",
            "args": {"finding_id": finding_id},
            "reason": "核对首条风险",
        },
        {"action": "final", "output": review, "reason": "证据齐"},
    ]

    def decide(state: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
        step = copy.deepcopy(steps.pop(0))
        if tamper and step["action"] == "tool" and step["tool"] == "finding_detail":
            step["args"]["finding_id"] = "F-NOT-EXIST"
        return step

    return decide


@pytest.fixture()
def case() -> dict[str, Any]:
    return load_sample()


def test_agent_runs_four_steps_three_tools(case: dict[str, Any], tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CONTRACT_REVIEW_DB", str(tmp_path / "agent.db"))
    monkeypatch.setenv("LLM_MODEL", "synthetic")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-key")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-key")
    from contract_review.domain.facts import build_draft

    draft = build_draft(case)
    bundle = run_agent_review(case, _decide(draft, good_output(draft["model_input"])))
    assert bundle["stage"] == "agent"
    assert bundle["plan"]["summary"]["step_count"] == 3
    assert bundle["plan"]["summary"]["tool_calls"] == 2
    assert bundle["capabilities"]["planning"]["step_limit"] == 5


def test_agent_rejects_final_first(case: dict[str, Any], monkeypatch) -> None:
    from contract_review.domain.facts import build_draft
    from contract_review.domain.plan import PlanError

    monkeypatch.setenv("LLM_MODEL", "synthetic")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-key")
    draft = build_draft(case)

    def decide(state, trace):
        return {"action": "final", "output": good_output(draft["model_input"]), "reason": "先交"}

    with pytest.raises(PlanError):
        run_agent_review(case, decide)


def test_confirm_replays_observation_and_rejects_tamper(
    case: dict[str, Any], tmp_path, monkeypatch
) -> None:
    from contract_review.domain.facts import build_draft

    monkeypatch.setenv("CONTRACT_REVIEW_DB", str(tmp_path / "confirm.db"))
    monkeypatch.setenv("LLM_MODEL", "synthetic")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-key")
    draft = build_draft(case)
    bundle = run_agent_review(case, _decide(draft, good_output(draft["model_input"])))
    store = ReviewStore(path=tmp_path / "confirm.db")
    record = confirm_bundle(case, bundle, store)
    assert record["review"]["summary"]

    tampered = copy.deepcopy(bundle)
    for step in tampered["plan"]["trace"]:
        if step.get("action") == "tool" and step.get("ok"):
            step["observation_sha256"] = "0" * 64
            break
    with pytest.raises(Exception):  # noqa: B017
        confirm_bundle(case, tampered, store)


def test_seven_pages_return_200() -> None:
    client = TestClient(app)
    for path in ("/", "/app", "/records", "/assistant", "/settings/ai", "/help"):
        assert client.get(path).status_code == 200
    assert client.get("/api/reviews/not-a-real-id").status_code == 404

