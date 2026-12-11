"""FastAPI presentation UI + A2A JSON-RPC (send + streaming) + REST APIs."""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bay_area_kids_events import AGENT_DISPLAY_NAME, AGENT_NAME, __version__
from bay_area_kids_events.a2a_client import KidSchedulerClient, kid_scheduler_url
from bay_area_kids_events.agent_logic import handle_user_text
from bay_area_kids_events.crew_agent import has_llm, llm_model
from bay_area_kids_events.tracectx import set_traceparent
from bay_area_kids_events.events import filter_events, get_event, list_events
from bay_area_kids_events.workflow import (
    diagrid_configured,
    get_orchestrator,
    raise_parent_approval,
    runtime_mode,
)

# Load local `.env` without clobbering Nasiko / shell-injected vars.
load_dotenv(override=False)

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
AGENT_CARD_PATH = ROOT / "AgentCard.json"

SEND_METHODS = {"message/send", "SendMessage"}
STREAM_METHODS = {"message/stream", "SendStreamingMessage"}


def load_agent_card() -> dict[str, Any]:
    with AGENT_CARD_PATH.open(encoding="utf-8") as fh:
        card = json.load(fh)
    port = os.environ.get("PORT", "8002")
    card.setdefault("url", f"http://localhost:{port}/")
    return card


app = FastAPI(title=AGENT_DISPLAY_NAME, version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ProposeBody(BaseModel):
    event_id: str
    requested_by: str = "ui"


class DecideBody(BaseModel):
    approved: bool
    parent: str = Field(default="Priya")
    note: str = ""


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"ok": True, "agent": AGENT_NAME, "version": __version__}


@app.get("/api/mode")
def api_mode() -> dict[str, Any]:
    orch = get_orchestrator()
    scheduler = KidSchedulerClient().ping()
    return {
        "mode": runtime_mode(),
        "label": "Durable (Diagrid)" if runtime_mode() == "durable" else "Local Mode",
        "agent": AGENT_NAME,
        "version": __version__,
        "crewai": True,
        "hasLlm": has_llm(),
        "llmModel": llm_model(),
        "kid_scheduler": scheduler,
        "dapr": {
            "app_id": os.environ.get("DAPR_APP_ID"),
            "grpc_endpoint_set": bool(os.environ.get("DAPR_GRPC_ENDPOINT")),
            "http_endpoint_set": bool(os.environ.get("DAPR_HTTP_ENDPOINT")),
            "api_token_set": bool(os.environ.get("DAPR_API_TOKEN")),
            "worker_started": bool(getattr(orch, "_worker_started", False)),
            "configured": diagrid_configured(),
        },
    }


@app.get("/api/events")
def api_events(
    region: str | None = None,
    day: str | None = None,
    weekend_only: bool = False,
    max_drive_minutes: int | None = None,
    age: int | None = None,
    city: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    events = filter_events(
        region=region,
        day=day,
        weekend_only=weekend_only,
        max_drive_minutes=max_drive_minutes,
        age=age,
        city=city,
        category=category,
    )
    return {"count": len(events), "events": events}


@app.get("/api/events/{event_id}")
def api_event(event_id: str) -> dict[str, Any]:
    event = get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@app.post("/api/propose")
def api_propose(body: ProposeBody) -> dict[str, Any]:
    if get_event(body.event_id) is None:
        raise HTTPException(status_code=404, detail="Event not found")
    try:
        return get_orchestrator().propose(body.event_id, requested_by=body.requested_by)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/approvals")
def api_approvals() -> dict[str, Any]:
    items = get_orchestrator().list_approvals()
    return {"count": len(items), "approvals": items}


@app.get("/api/approvals/{workflow_id}")
def api_approval(workflow_id: str) -> dict[str, Any]:
    item = get_orchestrator().get_approval(workflow_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    return item


@app.post("/api/approvals/{workflow_id}/decide")
def api_decide(workflow_id: str, body: DecideBody) -> dict[str, Any]:
    try:
        return raise_parent_approval(
            workflow_id,
            approved=body.approved,
            parent=body.parent,
            note=body.note,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/.well-known/agent.json")
@app.get("/.well-known/agent-card.json")
@app.get("/AgentCard.json")
def agent_card() -> JSONResponse:
    return JSONResponse(load_agent_card())


@app.post("/")
@app.post("/a2a")
@app.post("/jsonrpc")
async def a2a_jsonrpc(request: Request):
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            },
            status_code=400,
        )

    if not isinstance(payload, dict):
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            },
            status_code=400,
        )

    set_traceparent(request.headers.get("traceparent"))
    req_id = payload.get("id")
    method = payload.get("method")
    if method not in SEND_METHODS | STREAM_METHODS:
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        )

    params = payload.get("params") or {}
    message = params.get("message") if isinstance(params, dict) else {}
    text = _message_text(message)
    if not text:
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Missing message text"},
            }
        )

    if method in STREAM_METHODS:
        return StreamingResponse(
            _stream_a2a(req_id=req_id, message=message if isinstance(message, dict) else {}, text=text),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    handled = handle_user_text(text, get_orchestrator())
    task = _build_task(message if isinstance(message, dict) else {}, handled)
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": task})


def _build_task(message: dict[str, Any], handled: dict[str, Any]) -> dict[str, Any]:
    response_message = {
        "role": "agent",
        "messageId": str(uuid.uuid4()),
        "parts": [{"kind": "text", "text": handled["text"]}],
        "metadata": {
            "events": handled.get("events") or [],
            "approval": handled.get("approval"),
            "engine": handled.get("engine"),
        },
    }
    return {
        "kind": "task",
        "id": str(uuid.uuid4()),
        "contextId": message.get("contextId") or str(uuid.uuid4()),
        "status": {"state": "completed", "timestamp": _ts()},
        "history": [message, response_message],
        "artifacts": [
            {
                "artifactId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": handled["text"]}],
            }
        ],
    }


def _stream_a2a(*, req_id: Any, message: dict[str, Any], text: str) -> Iterator[str]:
    task_id = str(uuid.uuid4())
    context_id = message.get("contextId") or str(uuid.uuid4())
    artifact_id = str(uuid.uuid4())

    def event(result: dict[str, Any]) -> str:
        return f"data: {json.dumps({'jsonrpc': '2.0', 'id': req_id, 'result': result})}\n\n"

    yield event(
        {
            "kind": "status-update",
            "taskId": task_id,
            "contextId": context_id,
            "status": {"state": "working", "timestamp": _ts()},
            "final": False,
        }
    )

    try:
        handled = handle_user_text(text, get_orchestrator())
        reply = handled.get("text") or ""
    except Exception as exc:  # noqa: BLE001
        yield event(
            {
                "kind": "status-update",
                "taskId": task_id,
                "contextId": context_id,
                "status": {
                    "state": "failed",
                    "timestamp": _ts(),
                    "message": {
                        "role": "agent",
                        "messageId": str(uuid.uuid4()),
                        "parts": [{"kind": "text", "text": str(exc)}],
                    },
                },
                "final": True,
            }
        )
        return

    yield event(
        {
            "kind": "artifact-update",
            "taskId": task_id,
            "contextId": context_id,
            "artifact": {
                "artifactId": artifact_id,
                "parts": [{"kind": "text", "text": reply}],
            },
            "append": False,
            "lastChunk": True,
        }
    )

    completed_task = {
        "kind": "task",
        "id": task_id,
        "contextId": context_id,
        "status": {"state": "completed", "timestamp": _ts()},
        "artifacts": [
            {
                "artifactId": artifact_id,
                "parts": [{"kind": "text", "text": reply}],
            }
        ],
    }
    yield event(completed_task)
    yield event(
        {
            "kind": "status-update",
            "taskId": task_id,
            "contextId": context_id,
            "status": {"state": "completed", "timestamp": _ts()},
            "final": True,
        }
    )


def _message_text(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    parts = message.get("parts") or []
    bits: list[str] = []
    for part in parts:
        if isinstance(part, str):
            bits.append(part)
        elif isinstance(part, dict) and part.get("text"):
            bits.append(str(part["text"]))
    if bits:
        return "\n".join(bits).strip()
    return str(message.get("text") or "").strip()


def _ts() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.on_event("startup")
def _startup() -> None:
    load_dotenv(override=False)
    _ = list_events()
    orch = get_orchestrator()
    mode = runtime_mode()
    worker = bool(getattr(orch, "_worker_started", False))
    logger.info(
        "Bay Area Kids Events v%s starting | diagrid=%s mode=%s worker_started=%s | "
        "KID_SCHEDULER_URL=%s | crewai=true hasLlm=%s llm_model=%s",
        __version__,
        diagrid_configured(),
        mode,
        worker,
        kid_scheduler_url(),
        has_llm(),
        llm_model(),
    )
    print(
        f"[bay_area_kids_events] v{__version__} | Diagrid workflow: "
        f"{'configured' if diagrid_configured() else 'local-fallback'} "
        f"(mode={mode}, worker_started={worker}) | "
        f"KID_SCHEDULER_URL={kid_scheduler_url()} | "
        f"CrewAI LLM model={llm_model()} hasLlm={has_llm()}",
        flush=True,
    )
