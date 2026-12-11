from __future__ import annotations

import json

import pytest

from bay_area_kids_events.crew_agent import (
    build_crewai_tools,
    crew_tool_names,
    has_llm,
    llm_model,
    tool_check_event_with_kid_scheduler,
    tool_list_pending_approvals,
    tool_request_parent_approval,
    tool_search_bay_area_kids_events,
)


def test_llm_defaults_and_has_llm(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("MODEL", raising=False)
    assert has_llm() is False
    assert llm_model() == "openai/gpt-6.1-terra"

    monkeypatch.setenv("MODEL", "openai/gpt-test")
    assert llm_model() == "openai/gpt-test"

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert has_llm() is True


def test_tool_search_filters_events():
    raw = tool_search_bay_area_kids_events(region="East Bay", max_drive_minutes=40, age=4)
    data = json.loads(raw)
    assert data["count"] >= 1
    assert all(e["region"] == "East Bay" for e in data["events"])
    assert all(e["drive_minutes_from_brentwood"] <= 40 for e in data["events"])


def test_tool_check_and_request_and_list(orchestrator, monkeypatch):
    from bay_area_kids_events import crew_agent
    from bay_area_kids_events.a2a_client import KidSchedulerClient

    class Stub(KidSchedulerClient):
        def check_event(self, event):
            return {
                "ok": True,
                "target_url": "http://stub",
                "transport": "a2a_jsonrpc",
                "answer": f"OK for {event['title']}",
                "crew_steps": [],
                "latency_ms": 1,
                "error": None,
            }

    monkeypatch.setattr(crew_agent, "KidSchedulerClient", Stub)

    checked = json.loads(tool_check_event_with_kid_scheduler("brentwood-farmers-kids-zone"))
    assert checked["ok"] is True
    assert "Brentwood" in checked["answer"]

    proposed = json.loads(tool_request_parent_approval("brentwood-farmers-kids-zone", requested_by="crewai"))
    assert proposed["ok"] is True
    assert proposed["status"] == "WAITING_FOR_PARENT_APPROVAL"
    assert proposed["workflow_id"]

    listed = json.loads(tool_list_pending_approvals())
    assert listed["count"] >= 1
    assert any(a["workflow_id"] == proposed["workflow_id"] for a in listed["approvals"])


def test_crewai_tools_register():
    tools = build_crewai_tools()
    names = {getattr(t, "name", None) or getattr(t, "__name__", None) for t in tools}
    for expected in crew_tool_names():
        assert expected in names
    assert len(tools) == 4


def test_build_event_scout_agent_shape(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")
    from bay_area_kids_events.crew_agent import build_event_scout_agent

    agent = build_event_scout_agent()
    assert agent.role == "Bay Area Kids Event Scout"
    assert agent.max_iter == 5
    assert agent.allow_delegation is False
    assert len(agent.tools) == 4
