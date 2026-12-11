"""Real A2A JSON-RPC client for Kid Scheduler, with local /api/ask fallback."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

import httpx

from bay_area_kids_events.events import Event, format_event_blurb

DEFAULT_KID_SCHEDULER_URL = "http://localhost:8001"


def kid_scheduler_url() -> str:
    return (os.environ.get("KID_SCHEDULER_URL") or DEFAULT_KID_SCHEDULER_URL).rstrip("/")


def build_schedule_check_prompt(event: Event) -> str:
    return (
        "We found a Bay Area kids' event: "
        f"{event['title']} in {event['city']} on {event['day']} {event['time_window']} "
        f"(ages {event['age_min']}-{event['age_max']}, "
        f"~{event['drive_minutes_from_brentwood']} min from Brentwood). "
        "Check Maya, Leo, and Sam's schedules for conflicts, who can drive, "
        "and whether we should propose this to the parents for approval."
    )


def build_a2a_message_send(text: str, *, request_id: str | None = None) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id or str(uuid.uuid4()),
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": text}],
            }
        },
    }


def extract_text_from_a2a_result(payload: Any) -> str:
    """Pull readable text from common A2A JSON-RPC response shapes."""
    if payload is None:
        return ""
    if isinstance(payload, str):
        return payload.strip()
    if not isinstance(payload, dict):
        return str(payload)

    if "error" in payload and payload["error"]:
        err = payload["error"]
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)

    result = payload.get("result", payload)
    if isinstance(result, str):
        return result.strip()
    if not isinstance(result, dict):
        return str(result)

    # Direct message reply
    message = result.get("message") or result.get("status", {}).get("message")
    text = _parts_to_text(message)
    if text:
        return text

    # Task with artifacts / history
    artifacts = result.get("artifacts") or result.get("task", {}).get("artifacts") or []
    chunks: list[str] = []
    for artifact in artifacts:
        chunks.append(_parts_to_text(artifact))
    history = result.get("history") or result.get("task", {}).get("history") or []
    for item in history:
        chunks.append(_parts_to_text(item))
    joined = "\n".join(c for c in chunks if c).strip()
    if joined:
        return joined

    if "answer" in result:
        return str(result["answer"]).strip()
    if "text" in result:
        return str(result["text"]).strip()
    return ""


def _parts_to_text(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node.strip()
    if not isinstance(node, dict):
        return ""
    if "text" in node and isinstance(node["text"], str):
        return node["text"].strip()
    parts = node.get("parts") or []
    bits: list[str] = []
    for part in parts:
        if isinstance(part, str):
            bits.append(part)
        elif isinstance(part, dict):
            if part.get("text"):
                bits.append(str(part["text"]))
            elif part.get("kind") == "text" and part.get("text"):
                bits.append(str(part["text"]))
    return "\n".join(bits).strip()


def extract_crew_steps(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    result = payload.get("result", payload)
    if not isinstance(result, dict):
        return []
    steps = result.get("crew_steps") or result.get("steps") or []
    if isinstance(steps, list):
        return [s for s in steps if isinstance(s, dict)]
    return []


class KidSchedulerClient:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = (base_url or kid_scheduler_url()).rstrip("/")
        self.timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, transport=self._transport)

    def ping(self) -> dict[str, Any]:
        started = time.perf_counter()
        url = f"{self.base_url}/healthz"
        try:
            with self._client() as client:
                resp = client.get(url)
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": resp.status_code < 500,
                "status_code": resp.status_code,
                "target_url": self.base_url,
                "latency_ms": latency,
                "error": None if resp.status_code < 500 else resp.text[:200],
            }
        except Exception as exc:  # noqa: BLE001 — degrade gracefully offline
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "status_code": None,
                "target_url": self.base_url,
                "latency_ms": latency,
                "error": str(exc),
            }

    def ask(self, text: str) -> dict[str, Any]:
        """Prefer A2A JSON-RPC message/send; fall back to /api/ask for local Kid Scheduler."""
        started = time.perf_counter()
        a2a_url = self.base_url
        payload = build_a2a_message_send(text)
        try:
            with self._client() as client:
                resp = client.post(
                    a2a_url,
                    json=payload,
                    headers={
                        "Content-Type": "application/json",
                        "A2A-Version": "0.3",
                        "Accept": "application/json",
                    },
                )
            if resp.status_code == 404 or _method_unsupported(resp):
                return self._ask_fallback(text, started, reason=f"a2a_status_{resp.status_code}")
            latency = int((time.perf_counter() - started) * 1000)
            data = _safe_json(resp)
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "target_url": a2a_url,
                    "transport": "a2a_jsonrpc",
                    "answer": extract_text_from_a2a_result(data) or resp.text[:500],
                    "crew_steps": extract_crew_steps(data),
                    "latency_ms": latency,
                    "error": f"HTTP {resp.status_code}",
                    "raw": data,
                }
            answer = extract_text_from_a2a_result(data) or resp.text[:500]
            return {
                "ok": True,
                "target_url": a2a_url,
                "transport": "a2a_jsonrpc",
                "answer": answer,
                "crew_steps": extract_crew_steps(data),
                "latency_ms": latency,
                "error": None,
                "raw": data,
            }
        except Exception as exc:  # noqa: BLE001
            # Network / connection errors: try local fallback once, then degrade.
            try:
                return self._ask_fallback(text, started, reason=str(exc))
            except Exception as fallback_exc:  # noqa: BLE001
                latency = int((time.perf_counter() - started) * 1000)
                return {
                    "ok": False,
                    "target_url": a2a_url,
                    "transport": "offline",
                    "answer": (
                        "Kid Scheduler is offline. Proceeding with a local heuristic: "
                        "assume no hard conflicts and request parent approval."
                    ),
                    "crew_steps": [],
                    "latency_ms": latency,
                    "error": f"{exc}; fallback failed: {fallback_exc}",
                    "raw": None,
                }

    def check_event(self, event: Event) -> dict[str, Any]:
        prompt = build_schedule_check_prompt(event)
        result = self.ask(prompt)
        result["event_id"] = event.get("id")
        result["prompt"] = prompt
        result["event_blurb"] = format_event_blurb(event)
        return result

    def confirm_approval(self, event: Event, *, parent: str, note: str = "") -> dict[str, Any]:
        text = (
            f"Parents approved the Bay Area kids' event via {parent}: "
            f"{format_event_blurb(event)}. "
            f"Please note it on the family schedule."
            + (f" Note: {note}" if note else "")
        )
        return self.ask(text)

    def _ask_fallback(self, text: str, started: float, *, reason: str) -> dict[str, Any]:
        url = f"{self.base_url}/api/ask"
        try:
            with self._client() as client:
                resp = client.post(url, json={"question": text, "text": text, "message": text})
            latency = int((time.perf_counter() - started) * 1000)
            data = _safe_json(resp)
            answer = ""
            if isinstance(data, dict):
                answer = str(
                    data.get("answer")
                    or data.get("text")
                    or data.get("response")
                    or extract_text_from_a2a_result(data)
                    or ""
                ).strip()
            if not answer:
                answer = (resp.text or "")[:500]
            ok = resp.status_code < 400 and bool(answer)
            return {
                "ok": ok,
                "target_url": url,
                "transport": "api_ask",
                "answer": answer
                or (
                    "Kid Scheduler /api/ask returned an empty body. "
                    "Using local heuristic: propose to parents."
                ),
                "crew_steps": extract_crew_steps(data) if isinstance(data, dict) else [],
                "latency_ms": latency,
                "error": None if ok else f"HTTP {resp.status_code} ({reason})",
                "raw": data,
            }
        except Exception as exc:  # noqa: BLE001
            latency = int((time.perf_counter() - started) * 1000)
            return {
                "ok": False,
                "target_url": url,
                "transport": "offline",
                "answer": (
                    "Kid Scheduler is offline. Proceeding with a local heuristic: "
                    "assume no hard conflicts and request parent approval."
                ),
                "crew_steps": [],
                "latency_ms": latency,
                "error": f"{reason}; {exc}",
                "raw": None,
            }


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:  # noqa: BLE001
        return {"text": resp.text}


def _method_unsupported(resp: httpx.Response) -> bool:
    if resp.status_code == 405:
        return True
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(data, dict):
        return False
    err = data.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        message = str(err.get("message") or "").lower()
        if code == -32601:
            return True
        if "not found" in message or "unsupported" in message or "method" in message:
            return True
    return False
