"""A2A server + local demo Web UI.

    uv run serve        # http://localhost:8000

Endpoints
  GET  /                              Kid Scheduler demo UI
  GET  /static/*                      UI assets (read-only, shipped in image)
  GET  /api/mode|schedule|graph/stats demo inspector APIs
  POST /api/chat|/api/demo/{id}|/api/tools/{name}
  GET  /.well-known/agent-card.json   agent card (also /.well-known/agent.json)
  POST /                              JSON-RPC, A2A v1.0 and v0.3 method names
  GET  /healthz                       liveness

If the Diagrid connection is missing, the server still starts: the Web UI falls
back to Offline / Local LLM mode, and A2A tasks surface setup instructions
instead of a crash loop.

Tasks live in Nasiko's state store when the platform provides one
(NASIKO_STATE_URL, see nasiko_state.py), otherwise in memory. With the store,
a task cut by a restart is finished by GetTask (get_task.py).
"""

import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from a2a.helpers.proto_helpers import get_text_parts, new_task_from_user_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentExtension,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    TaskState,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import db, telemetry
from .crew import CREW_ROSTER
from .demo_api import (
    DEMO_SCENARIOS,
    detect_mode,
    family_schedule,
    graph_stats,
    run_scenario_offline,
    run_tool,
)
from .durable import DurableAgent
from .get_task import WORKFLOW_KEY, SreRequestHandler
from .local_ask import local_llm_ask, offline_ask
from .nasiko_state import install_shutdown_hooks, make_task_store

log = logging.getLogger("kid_scheduler.server")
STATIC_DIR = Path(__file__).resolve().parent / "static"

PORT = int(os.environ.get("PORT", "8000"))
PUBLIC_URL = os.environ.get("PUBLIC_URL", f"http://localhost:{PORT}/")


def load_card() -> AgentCard:
    """AgentCard.json (repo root) is the single source of truth: Nasiko reads it
    at deploy time, and we serve the same identity and skills at runtime."""
    f = json.loads(Path("AgentCard.json").read_text())
    return AgentCard(
        name=f["name"],
        description=f["description"],
        version=f["version"],
        provider=AgentProvider(**f["provider"]) if f.get("provider") else None,
        # Both protocol versions on one endpoint: Nasiko's client tries v0.3 first.
        supported_interfaces=[
            AgentInterface(url=PUBLIC_URL, protocol_binding="JSONRPC", protocol_version="1.0"),
            AgentInterface(url=PUBLIC_URL, protocol_binding="JSONRPC", protocol_version="0.3"),
        ],
        capabilities=AgentCapabilities(
            streaming=True,  # Nasiko recovers a reply cut by a restart only from an open stream
            push_notifications=False,
            # e.g. urn:nasiko:a2a:resumable-tasks:v1: GetTask finishes a task cut by a restart.
            extensions=[
                AgentExtension(uri=e["uri"], description=e.get("description", ""), required=e.get("required", False))
                for e in f.get("capabilities", {}).get("extensions", [])
            ],
        ),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id=s["id"], name=s["name"], description=s["description"],
                tags=s.get("tags", []), examples=s.get("examples", []),
                input_modes=["text/plain"], output_modes=["text/plain"],
            )
            for s in f["skills"]
        ],
    )


def user_text(context: RequestContext) -> str:
    """The question: the message's FIRST text part. Nasiko appends more parts
    (the current date and time, org policy, agent knowledge), which
    `get_user_input()` would join into the question."""
    texts = get_text_parts(context.message.parts) if context.message else []
    return texts[0].strip() if texts else ""


def platform_notes(context: RequestContext) -> str:
    """The later text parts (date, policy, ...): given to the model as context, not as the question."""
    texts = get_text_parts(context.message.parts) if context.message else []
    return "\n\n".join(t.strip() for t in texts[1:] if t.strip())


class GraphAgentExecutor(AgentExecutor):
    def __init__(self, agent: DurableAgent, startup_error: str | None) -> None:
        self.agent = agent
        self.startup_error = startup_error

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task
        if task is None:
            task = new_task_from_user_message(context.message)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)

        def say(text: str):
            return updater.new_agent_message([new_text_part(text)])

        headers = context.call_context.state.get("headers", {}) if context.call_context else {}
        traceparent = headers.get("traceparent")
        # Recorded on the task before the workflow starts, so GetTask can find the
        # workflow after a restart (get_task.py).
        instance_id = self.agent.new_instance_id(task.context_id, traceparent)
        await updater.update_status(
            TaskState.TASK_STATE_WORKING,
            message=say("Searching the knowledge graph…"),
            metadata={WORKFLOW_KEY: instance_id},
        )
        attrs = {"session.id": task.context_id, "workflow.id": instance_id}
        with telemetry.turn_span(traceparent, os.environ.get("AGENT_NAME", "kid-scheduler"), **attrs) as span:
            try:
                if self.startup_error:
                    raise RuntimeError(self.startup_error)
                prompt = user_text(context)
                if not prompt:
                    raise ValueError("Send a text message with your question.")
                # contextId == conversation, so follow-up questions keep context.
                answer = await self.agent.ask(
                    prompt, task.context_id, traceparent, instance_id=instance_id, context=platform_notes(context)
                )
                await updater.add_artifact([new_text_part(answer)], name="answer")
                await updater.complete()
            except Exception as e:
                log.error("task %s failed: %s", task.id, e)
                span.record_exception(e)
                await updater.failed(say(f"Agent error: {e}"))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        # A turn is one workflow; terminating it on cancel is a riff.
        raise NotImplementedError("cancel is not supported")


_V03_TO_V10 = {"message/send": "SendMessage", "message/stream": "SendStreamingMessage"}


class NasikoCompat:
    """Nasiko's A2A client calls the v0.3 method names (`message/stream`) with a
    v1.0 body (`A2A-Version: 1.0`, role `ROLE_USER`, parts without `kind`). The
    Python SDK routes by method name to its strict v0.3 adapter, which rejects
    `ROLE_USER`. When the body is v1.0-shaped, use the v1.0 method name."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        chunks, more = [], True
        while more:
            msg = await receive()
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        hdrs = {k.decode().lower(): v.decode(errors="replace") for k, v in scope["headers"]}
        try:
            req = json.loads(body)
            params = req.get("params") or {}
            msg = params.get("message") or {}
            # Which methods arrive, for which task (ids only, never content). After a crash
            # this shows how the platform reconnects: GetTask polls, a resend, or nothing.
            log.info(
                "a2a %s task=%s context=%s message=%s",
                req.get("method"),
                params.get("id") or params.get("taskId") or msg.get("taskId") or msg.get("task_id"),
                params.get("contextId") or msg.get("contextId") or msg.get("context_id"),
                msg.get("messageId") or msg.get("message_id"),
            )
            role = msg.get("role", "")
            if req.get("method") in _V03_TO_V10 and str(role).startswith("ROLE_"):
                req["method"] = _V03_TO_V10[req["method"]]
                body = json.dumps(req).encode()
            elif req.get("method") in _V03_TO_V10:
                log.info("a2a compat: kept %s role=%r keys=%s", req.get("method"), role, sorted(req))
        except (ValueError, AttributeError, TypeError) as e:
            # Shape only, never content: helps when a proxy changes the body.
            log.warning(
                "a2a compat: unparsed body (%s) len=%d encoding=%s type=%s head=%r",
                type(e).__name__, len(body), hdrs.get("content-encoding"), hdrs.get("content-type"), body[:16],
            )
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        headers = [(k, v) for k, v in scope["headers"] if k != b"content-length"]
        headers.append((b"content-length", str(len(body)).encode()))
        await self.app({**scope, "headers": headers}, replay, send)


def graph_self_check() -> None:
    """Open the graph at boot and log the outcome, so a broken deploy says why
    in the platform's logs (tool errors otherwise only reach the model)."""
    ctx = f"uid={os.getuid()} cwd={os.getcwd()}"
    try:
        n = db.read("MATCH (n) RETURN count(n) AS nodes")[0]["nodes"]
        log.info("[graph] OK %s nodes=%s (%s)", db.GRAPH_PATH, n, ctx)
    except Exception as e:
        log.error("[graph] FAILED to open %s (%s): %s", db.GRAPH_PATH, ctx, e)


def build_app() -> Starlette:
    agent = DurableAgent()
    startup_error: str | None = None
    try:
        agent.start()
    except Exception as e:
        startup_error = str(e)
        log.error("durable runtime not started: %s", e)

    card = load_card()
    handler = SreRequestHandler(
        agent_executor=GraphAgentExecutor(agent, startup_error),
        task_store=make_task_store(),  # Nasiko's durable store, or memory when there is none
        agent_card=card,
        agent=agent,
        durable=startup_error is None,
    )

    async def healthz(_):
        mode = detect_mode()
        return JSONResponse(
            {
                "ok": True,
                "durable": startup_error is None,
                "mode": mode["mode"],
                "label": mode["label"],
            }
        )

    async def ui_index(_):
        return FileResponse(STATIC_DIR / "index.html")

    async def api_mode(_):
        return JSONResponse(detect_mode())

    async def api_scenarios(_):
        return JSONResponse({"scenarios": DEMO_SCENARIOS})

    async def api_schedule(_):
        return JSONResponse(family_schedule())

    async def api_graph_stats(_):
        return JSONResponse(graph_stats())

    async def api_tool(request: Request):
        name = request.path_params["name"]
        body = {}
        if request.headers.get("content-type", "").startswith("application/json"):
            body = await request.json()
        args = body.get("args") if isinstance(body, dict) and "args" in body else body
        return JSONResponse(run_tool(name, args if isinstance(args, dict) else {}))

    async def api_demo(request: Request):
        scenario_id = request.path_params["id"]
        mode = detect_mode()
        scenario = next((s for s in DEMO_SCENARIOS if s["id"] == scenario_id), None)
        if not scenario:
            return JSONResponse({"error": f"Unknown scenario {scenario_id}"}, status_code=404)

        # Durable Mode + LLM: run the real 3-agent crew (including #crash scenario).
        if mode["mode"] == "durable" and startup_error is None:
            prompt = scenario["prompt"]
            try:
                crew = await agent.ask_crew(prompt, f"ui-{uuid.uuid4().hex[:8]}")
                return JSONResponse(
                    {
                        "scenario": scenario,
                        "prompt": prompt,
                        "mode": mode,
                        "answer": crew.answer,
                        "crew_steps": crew.crew_steps,
                        "crew_decision": crew.crew_decision,
                        "roster": mode.get("crew"),
                        "trace": [{"note": "durable 3-agent crew workflow on Diagrid"}],
                    }
                )
            except Exception as e:
                log.exception("durable demo failed; falling back offline")
                offline = run_scenario_offline(scenario_id)
                offline["answer"] = f"(Durable ask failed: {e})\n\n" + offline.get("answer", "")
                offline["prompt"] = prompt
                return JSONResponse(offline)

        # Local LLM without Diagrid.
        if mode["mode"] == "local-llm":
            try:
                result = local_llm_ask(scenario["prompt"])
                return JSONResponse(
                    {
                        "scenario": scenario,
                        "prompt": scenario["prompt"],
                        "mode": mode,
                        "answer": result["answer"],
                        "crew_steps": result.get("crew_steps"),
                        "crew_decision": result.get("crew_decision"),
                        "roster": result.get("roster") or mode.get("crew"),
                        "trace": result.get("trace"),
                    }
                )
            except Exception as e:
                log.exception("local LLM demo failed; falling back offline")
                offline = run_scenario_offline(scenario_id)
                offline["answer"] = f"(Local LLM failed: {e})\n\n" + offline.get("answer", "")
                offline["prompt"] = scenario["prompt"]
                return JSONResponse(offline)

        offline = run_scenario_offline(scenario_id)
        offline["prompt"] = scenario["prompt"]
        return JSONResponse(offline)

    async def api_chat(request: Request):
        body = await request.json()
        prompt = (body.get("prompt") or "").strip()
        if not prompt:
            return JSONResponse({"error": "prompt required"}, status_code=400)
        mode = detect_mode()

        if mode["mode"] == "durable" and startup_error is None:
            try:
                crew = await agent.ask_crew(prompt, f"ui-{uuid.uuid4().hex[:8]}")
                return JSONResponse(
                    {
                        "mode": mode,
                        "answer": crew.answer,
                        "crew_steps": crew.crew_steps,
                        "crew_decision": crew.crew_decision,
                        "roster": mode.get("crew"),
                        "trace": [{"note": "durable 3-agent crew workflow on Diagrid"}],
                    }
                )
            except Exception as e:
                log.exception("durable chat failed")
                fallback = offline_ask(prompt)
                fallback["answer"] = f"(Durable ask failed: {e})\n\n" + fallback["answer"]
                fallback["mode"] = mode
                return JSONResponse(fallback)

        if mode["mode"] == "local-llm":
            try:
                result = local_llm_ask(prompt)
                result["mode"] = mode
                return JSONResponse(result)
            except Exception as e:
                log.exception("local LLM chat failed")
                fallback = offline_ask(prompt)
                fallback["answer"] = f"(Local LLM failed: {e})\n\n" + fallback["answer"]
                fallback["mode"] = mode
                return JSONResponse(fallback)

        result = offline_ask(prompt)
        result["mode"] = mode
        return JSONResponse(result)

    async def api_crew(_):
        return JSONResponse({"roster": CREW_ROSTER, "process": "sequential"})

    @asynccontextmanager
    async def lifespan(_app):
        log.info("%s listening on %s (UI + A2A)", card.name, PUBLIC_URL)
        yield
        agent.shutdown()

    # UI/API routes first; A2A JSON-RPC stays on POST /.
    app = Starlette(
        routes=[
            Route("/", ui_index, methods=["GET"]),
            Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
            Route("/healthz", healthz),
            Route("/api/mode", api_mode),
            Route("/api/crew", api_crew),
            Route("/api/scenarios", api_scenarios),
            Route("/api/schedule", api_schedule),
            Route("/api/graph/stats", api_graph_stats),
            Route("/api/tools/{name}", api_tool, methods=["POST"]),
            Route("/api/demo/{id}", api_demo, methods=["POST"]),
            Route("/api/chat", api_chat, methods=["POST"]),
            *create_agent_card_routes(card),
            *create_agent_card_routes(card, card_url="/.well-known/agent.json"),
            *create_jsonrpc_routes(handler, "/", enable_v0_3_compat=True),
        ],
        lifespan=lifespan,
    )
    install_shutdown_hooks(app)  # flush pending task writes when the server stops
    return app


def main() -> None:
    from .logs import setup_logging

    setup_logging()
    telemetry.init_telemetry(os.environ.get("AGENT_NAME", "kid-scheduler"))
    graph_self_check()
    uvicorn.run(NasikoCompat(build_app()), host="0.0.0.0", port=PORT, log_config=None)


if __name__ == "__main__":
    main()
