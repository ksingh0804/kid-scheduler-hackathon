from __future__ import annotations

import json
from pathlib import Path


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["agent"] == "bay_area_kids_events"


def test_api_mode_local(client):
    resp = client.get("/api/mode")
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "local"
    assert "Local" in body["label"]
    assert "kid_scheduler" in body
    assert body["crewai"] is True
    assert "hasLlm" in body
    assert body["hasLlm"] is False
    assert body["version"] == "0.2.0"


def test_api_events_and_filters(client):
    all_events = client.get("/api/events").json()
    assert all_events["count"] >= 12

    filtered = client.get("/api/events", params={"region": "East Bay", "age": 4, "max_drive_minutes": 40})
    assert filtered.status_code == 200
    data = filtered.json()
    assert data["count"] >= 1
    assert all(e["region"] == "East Bay" for e in data["events"])


def test_agent_card_routes(client):
    for path in ("/.well-known/agent.json", "/.well-known/agent-card.json", "/AgentCard.json"):
        resp = client.get(path)
        assert resp.status_code == 200
        card = resp.json()
        assert card["name"] == "bay_area_kids_events"
        assert card["version"] == "0.2.0"
        assert card["capabilities"]["streaming"] is True
        assert card["skills"]


def test_root_ui(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Bay Area Kids Events" in resp.text
    assert "Parent Approval" in resp.text


def test_propose_and_decide_endpoints(client):
    propose = client.post("/api/propose", json={"event_id": "brentwood-farmers-kids-zone"})
    assert propose.status_code == 200
    record = propose.json()
    assert record["status"] == "WAITING_FOR_PARENT_APPROVAL"
    wid = record["workflow_id"]

    listed = client.get("/api/approvals").json()
    assert any(a["workflow_id"] == wid for a in listed["approvals"])

    one = client.get(f"/api/approvals/{wid}")
    assert one.status_code == 200

    decide = client.post(
        f"/api/approvals/{wid}/decide",
        json={"approved": True, "parent": "Jordan", "note": "Let's go"},
    )
    assert decide.status_code == 200
    assert decide.json()["status"] == "APPROVED"


def test_propose_unknown_event(client):
    resp = client.post("/api/propose", json={"event_id": "missing-event"})
    assert resp.status_code == 404


def test_decide_unknown_workflow(client):
    resp = client.post(
        "/api/approvals/does-not-exist/decide",
        json={"approved": False, "parent": "Priya"},
    )
    assert resp.status_code == 404


def test_a2a_message_send_lists_events(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m1",
                "parts": [{"kind": "text", "text": "Find small-kid events in East Bay"}],
            }
        },
    }
    resp = client.post("/", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["jsonrpc"] == "2.0"
    assert body["id"] == "1"
    text = body["result"]["artifacts"][0]["parts"][0]["text"]
    assert "East Bay" in text or "Found" in text


def test_a2a_propose_best_creates_approval(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "2",
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m2",
                "parts": [
                    {
                        "kind": "text",
                        "text": (
                            "Find small-kid events in East Bay this weekend "
                            "and propose the best one for approval"
                        ),
                    }
                ],
            }
        },
    }
    resp = client.post("/", json=payload)
    assert resp.status_code == 200
    text = resp.json()["result"]["artifacts"][0]["parts"][0]["text"]
    assert "workflow" in text.lower() or "WAITING" in text or "approval" in text.lower()
    approvals = client.get("/api/approvals").json()
    assert approvals["count"] >= 1


def test_a2a_unknown_method(client):
    resp = client.post("/", json={"jsonrpc": "2.0", "id": 9, "method": "nope", "params": {}})
    assert resp.status_code == 200
    assert resp.json()["error"]["code"] == -32601


def test_agentcard_file_matches_package():
    root = Path(__file__).resolve().parents[1]
    card = json.loads((root / "AgentCard.json").read_text(encoding="utf-8"))
    assert card["name"] == "bay_area_kids_events"
    assert card["version"] == "0.2.0"
    assert card["capabilities"]["streaming"] is True
