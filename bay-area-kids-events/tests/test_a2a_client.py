from __future__ import annotations

import json

import httpx

from bay_area_kids_events.a2a_client import (
    KidSchedulerClient,
    build_a2a_message_send,
    build_schedule_check_prompt,
    extract_crew_steps,
    extract_text_from_a2a_result,
)
from bay_area_kids_events.events import get_event


def test_build_schedule_check_prompt_mentions_kids_and_event():
    event = get_event("oakland-zoo-tots-safari")
    prompt = build_schedule_check_prompt(event)
    assert "Oakland Zoo" in prompt
    assert "Maya, Leo, and Sam" in prompt
    assert "parents for approval" in prompt


def test_build_a2a_message_send_shape():
    body = build_a2a_message_send("hello")
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "message/send"
    assert body["params"]["message"]["parts"][0]["text"] == "hello"


def test_extract_text_from_task_artifacts():
    payload = {
        "jsonrpc": "2.0",
        "result": {
            "id": "t1",
            "artifacts": [{"parts": [{"kind": "text", "text": "All clear"}]}],
        },
    }
    assert extract_text_from_a2a_result(payload) == "All clear"
    assert extract_crew_steps({"result": {"crew_steps": [{"a": 1}]}}) == [{"a": 1}]


def test_a2a_success_path():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path in {"", "/"}
        data = json.loads(request.content.decode())
        assert data["method"] == "message/send"
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": data["id"],
                "result": {
                    "artifacts": [{"parts": [{"kind": "text", "text": "Jordan can drive"}]}],
                    "crew_steps": [{"step": "conflict_check"}],
                },
            },
        )

    transport = httpx.MockTransport(handler)
    client = KidSchedulerClient("http://scheduler.test", transport=transport)
    result = client.ask("check schedules")
    assert result["ok"] is True
    assert result["transport"] == "a2a_jsonrpc"
    assert "Jordan" in result["answer"]
    assert result["crew_steps"] == [{"step": "conflict_check"}]


def test_a2a_404_falls_back_to_api_ask():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path in {"", "/"}:
            return httpx.Response(404, json={"detail": "not found"})
        if request.url.path == "/api/ask":
            return httpx.Response(200, json={"answer": "Fallback says OK"})
        return httpx.Response(500, text="unexpected")

    transport = httpx.MockTransport(handler)
    client = KidSchedulerClient("http://scheduler.test", transport=transport)
    result = client.ask("hello")
    assert result["ok"] is True
    assert result["transport"] == "api_ask"
    assert result["answer"] == "Fallback says OK"
    assert any("/api/ask" in c for c in calls)


def test_a2a_method_not_found_falls_back():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path in {"", "/"}:
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "error": {"code": -32601, "message": "Method not found"}},
            )
        return httpx.Response(200, json={"answer": "via ask"})

    transport = httpx.MockTransport(handler)
    client = KidSchedulerClient("http://scheduler.test", transport=transport)
    result = client.ask("ping")
    assert result["transport"] == "api_ask"
    assert result["answer"] == "via ask"


def test_offline_degrades_gracefully():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    client = KidSchedulerClient("http://scheduler.test", transport=transport)
    result = client.ask("anyone home?")
    assert result["ok"] is False
    assert result["transport"] == "offline"
    assert "offline" in result["answer"].lower()
    assert result["error"]


def test_check_event_includes_prompt():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "result": {"artifacts": [{"parts": [{"text": "ok"}]}]}},
        )

    client = KidSchedulerClient(
        "http://scheduler.test",
        transport=httpx.MockTransport(handler),
    )
    event = get_event("brentwood-farmers-kids-zone")
    result = client.check_event(event)
    assert result["event_id"] == event["id"]
    assert "Bay Area kids' event" in result["prompt"]
