from __future__ import annotations

import json


def _parse_sse(body: str) -> list[dict]:
    events = []
    for block in body.split("\n\n"):
        block = block.strip()
        if not block.startswith("data:"):
            continue
        payload = block[len("data:") :].strip()
        events.append(json.loads(payload))
    return events


def test_send_streaming_message_sse(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "stream-1",
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "role": "ROLE_USER",
                "messageId": "m-stream",
                "parts": [{"text": "Find small-kid events in East Bay"}],
            }
        },
    }
    resp = client.post("/", json=payload)
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")
    events = _parse_sse(resp.text)
    assert len(events) >= 3
    assert events[0]["id"] == "stream-1"
    kinds = [e["result"].get("kind") for e in events]
    assert "status-update" in kinds
    assert "artifact-update" in kinds
    assert "task" in kinds
    assert any(
        e["result"].get("kind") == "status-update" and e["result"].get("status", {}).get("state") == "working"
        for e in events
    )
    assert any(
        e["result"].get("kind") == "status-update"
        and e["result"].get("status", {}).get("state") == "completed"
        and e["result"].get("final") is True
        for e in events
    )
    artifact = next(e for e in events if e["result"].get("kind") == "artifact-update")
    text = artifact["result"]["artifact"]["parts"][0]["text"]
    assert "East Bay" in text or "Found" in text


def test_message_stream_alias(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "stream-2",
        "method": "message/stream",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m2",
                "parts": [{"kind": "text", "text": "List East Bay kids events"}],
            }
        },
    }
    resp = client.post("/a2a", json=payload)
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events
    assert events[0]["jsonrpc"] == "2.0"


def test_message_send_still_works(client):
    payload = {
        "jsonrpc": "2.0",
        "id": "send-1",
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m3",
                "parts": [{"kind": "text", "text": "Find events in SF"}],
            }
        },
    }
    resp = client.post("/", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"]["status"]["state"] == "completed"
    assert body["result"]["artifacts"][0]["parts"][0]["text"]
