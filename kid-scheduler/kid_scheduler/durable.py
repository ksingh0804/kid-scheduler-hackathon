"""Durable execution: 3-agent Kid Scheduler crew as a Dapr workflow on Diagrid.

Diagrid's `DaprWorkflowAgentRunner` only wraps a *single* CrewAI Agent. We still
use that runner for tool registration, LLM activity wiring, and Diagrid metadata,
but register a parent workflow (`kid_scheduler_crew_workflow`) that runs the three
specialists sequentially — each LLM/tool call is still a durable activity.

Preserved:
  - CRASH_DEMO + #crash (first tool in the process that started the turn)
  - traceparent / recovery.py / GetTask collect()
"""

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Any

from diagrid.agent.crewai import (
    AgentWorkflowOutput,
    DaprWorkflowAgentRunner,
    Message,
    MessageRole,
)
from diagrid.agent.crewai import workflow as crewai_workflow

from . import llm, recovery, telemetry, trace
from .crew import AGENT_NAME, agent_specs_for_durable, create_facade_agent, format_crew_answer
from .crew_workflow import CREW_WORKFLOW_NAME, kid_scheduler_crew_workflow

log = logging.getLogger("kid_scheduler.durable")

REQUIRED_ENV = ("DAPR_APP_ID", "DAPR_GRPC_ENDPOINT", "DAPR_HTTP_ENDPOINT", "DAPR_API_TOKEN")
TURN_TIMEOUT_SECONDS = int(os.environ.get("INVOKE_TIMEOUT_SECONDS", "300"))
HISTORY_TURNS = 6


def missing_env() -> list[str]:
    return [k for k in REQUIRED_ENV if not os.environ.get(k)]


SETUP_HINT = (
    "Durable mode needs your Diagrid connection. In the Diagrid Console open "
    "Agents -> {agent} -> Authentication details and copy the values into these environment "
    "variables (on Nasiko: the agent's Settings -> Secrets, then restart): {missing}."
)


_begun_here: set[str] = set()
_resumed: set[str] = set()


def _note_resumed(instance_id: str, step: str) -> None:
    if instance_id in _begun_here or instance_id in _resumed:
        return
    _resumed.add(instance_id)
    log.warning(
        "RECOVERY: resuming workflow=%s at %s; its turn started in a process that is gone "
        "(crash or restart). Steps that finished before are not redone.",
        instance_id,
        step,
    )


def call_llm_with_trace(ctx: Any, input_data: dict[str, Any]) -> dict[str, Any]:
    _note_resumed(ctx.workflow_id, "call_llm_activity")
    tp = trace.traceparent_from_workflow_id(ctx.workflow_id)
    session = trace.session_from_workflow_id(ctx.workflow_id)
    for _ in range(3):
        try:
            with trace.activity_scope(tp), telemetry.llm_span(tp, llm.model_name(), **{"workflow.id": ctx.workflow_id}):
                return crewai_workflow.call_llm_activity(ctx, input_data)
        except Exception as e:
            if recovery.DEAD_FLOW not in str(e) or not session:
                raise
            log.warning(
                "RECOVERY: flow for workflow=%s has ended; waiting up to %ss for a new message in this conversation",
                ctx.workflow_id,
                int(recovery.RECOVERY_WAIT_SECONDS),
            )
            new = recovery.wait_for_live_traceparent(session, ctx.workflow_id, tp)
            if not new:
                raise
            log.warning("RECOVERY: resuming workflow=%s under a new live flow", ctx.workflow_id)
            tp = new
    raise RuntimeError(f"workflow {ctx.workflow_id}: no live flow after 3 attempts")


CRASH_DEMO = os.environ.get("CRASH_DEMO", "").lower() in ("1", "true", "yes")
_started_here: set[str] = set()


def execute_tool_maybe_crash(ctx: Any, input_data: dict[str, Any]) -> dict[str, Any]:
    _note_resumed(ctx.workflow_id, "execute_tool_activity")
    if CRASH_DEMO and ctx.workflow_id in _started_here:
        log.warning("CRASH_DEMO: killing the process mid-question (workflow=%s)", ctx.workflow_id)
        logging.shutdown()
        os._exit(1)
    tp = trace.traceparent_from_workflow_id(ctx.workflow_id)
    tool = input_data.get("tool_call", {}).get("name") if isinstance(input_data, dict) else None
    with telemetry.tool_span(tp, tool, **{"workflow.id": ctx.workflow_id}):
        return crewai_workflow.execute_tool_activity(ctx, input_data)


class Runner(DaprWorkflowAgentRunner):
    def _register_workflow_components(self) -> None:
        rt = self._workflow_runtime
        # Parent multi-agent crew workflow (primary).
        rt.register_workflow(kid_scheduler_crew_workflow, name=CREW_WORKFLOW_NAME)
        # Keep single-agent workflow registered under the Diagrid app name for console tooling.
        rt.register_workflow(crewai_workflow.agent_workflow, name=self.workflow_name)
        rt.register_activity(call_llm_with_trace, name="call_llm_activity")
        rt.register_activity(execute_tool_maybe_crash, name="execute_tool_activity")


FINISHED, LOST = "COMPLETED", ("FAILED", "TERMINATED")


@dataclass(frozen=True)
class Collected:
    text: str
    ok: bool = True


@dataclass
class CrewResult:
    answer: str
    crew_steps: list[dict[str, Any]]
    crew_decision: str | None = None
    prompt: str | None = None


class DurableAgent:
    def __init__(self) -> None:
        self._runner: Runner | None = None
        self._histories: dict[str, list[Message]] = {}
        self._live: set[str] = set()
        self._agent_specs: list[dict[str, Any]] = []

    def start(self) -> None:
        missing = missing_env()
        if missing:
            raise RuntimeError(SETUP_HINT.format(agent=AGENT_NAME, missing=", ".join(missing)))
        llm.install()
        self._agent_specs = agent_specs_for_durable()
        self._runner = Runner(agent=create_facade_agent(), name=AGENT_NAME)
        self._runner.start()
        log.info(
            "durable runtime started: crew_workflow=%s facade=%s model=%s agents=%s",
            CREW_WORKFLOW_NAME,
            self._runner.workflow_name,
            llm.describe(),
            [s["key"] for s in self._agent_specs],
        )

    def shutdown(self) -> None:
        if self._runner:
            self._runner.shutdown()

    @staticmethod
    def new_instance_id(session_id: str, traceparent: str | None) -> str:
        return trace.workflow_id(session_id, trace.valid(traceparent))

    async def ask(
        self,
        prompt: str,
        session_id: str,
        traceparent: str | None = None,
        instance_id: str | None = None,
        context: str | None = None,
    ) -> str:
        result = await self.ask_crew(
            prompt, session_id, traceparent=traceparent, instance_id=instance_id, context=context
        )
        return result.answer

    async def ask_crew(
        self,
        prompt: str,
        session_id: str,
        traceparent: str | None = None,
        instance_id: str | None = None,
        context: str | None = None,
    ) -> CrewResult:
        if self._runner is None:
            raise RuntimeError("Runner not started")
        r = self._runner
        client = r._workflow_client
        assert client is not None
        skey = trace.session_key(session_id)
        traceparent = trace.valid(traceparent)
        recovery.note_request(skey, traceparent)

        orphan = recovery.waiting_workflow(skey)
        if orphan:
            log.warning(
                'RECOVERY: turn attach workflow=%s ("continue" picked up an interrupted question)', orphan
            )
            question, crew = await self._crew_result(orphan, with_question=True)
            self._remember(session_id, question or prompt, crew.answer)
            recovered = (
                "↻ Recovered after a restart. Your earlier question"
                + (f" (“{question}”)" if question else "")
                + " was finished from its last checkpoint:\n\n"
                + crew.answer
            )
            return CrewResult(
                answer=recovered,
                crew_steps=crew.crew_steps,
                crew_decision=crew.crew_decision,
                prompt=question or prompt,
            )

        instance_id = instance_id or trace.workflow_id(session_id, traceparent)
        if CRASH_DEMO and "#crash" in prompt:
            _started_here.add(instance_id)
        _begun_here.add(instance_id)
        log.info("crew turn start workflow=%s traceparent=%s", instance_id, "yes" if traceparent else "MISSING")
        self._live.add(instance_id)
        try:
            await asyncio.to_thread(
                client.schedule_new_workflow,
                workflow=kid_scheduler_crew_workflow,
                input={
                    "prompt": prompt,
                    "session_id": session_id,
                    "context": context or "",
                    "agent_specs": self._agent_specs,
                },
                instance_id=instance_id,
            )
            _, crew = await self._crew_result(instance_id)
        finally:
            self._live.discard(instance_id)
        self._remember(session_id, prompt, crew.answer)
        return crew

    async def collect(self, instance_id: str, session_id: str) -> Collected | None:
        if self._runner is None:
            raise RuntimeError("Runner not started")
        if instance_id in self._live:
            return None
        client = self._runner._workflow_client
        assert client is not None
        state = await asyncio.to_thread(client.get_workflow_state, instance_id, fetch_payloads=True)
        if state is None:
            return Collected(f"Agent error: workflow {instance_id} not found (it never started)", ok=False)
        status = state.runtime_status.name
        if status != FINISHED and status not in LOST:
            return None
        try:
            question, crew = _crew_outcome(instance_id, state, with_question=True)
        except RuntimeError as e:
            return Collected(f"Agent error: {e}", ok=False)
        log.warning(
            "RECOVERY: turn collected workflow=%s (finished after a restart; answer handed back via GetTask)",
            instance_id,
        )
        self._remember(session_id, question or "", crew.answer)
        return Collected(crew.answer)

    async def _crew_result(self, instance_id: str, with_question: bool = False) -> tuple[str | None, CrewResult]:
        client = self._runner._workflow_client  # type: ignore[union-attr]
        state = await asyncio.to_thread(
            client.wait_for_workflow_completion, instance_id, timeout_in_seconds=TURN_TIMEOUT_SECONDS
        )
        if state is None:
            raise TimeoutError(f"workflow {instance_id} did not finish in {TURN_TIMEOUT_SECONDS}s")
        return _crew_outcome(instance_id, state, with_question)

    def _remember(self, session_id: str, prompt: str, answer: str) -> None:
        self._histories[session_id] = [
            *self._histories.get(session_id, []),
            Message(role=MessageRole.USER, content=prompt),
            Message(role=MessageRole.ASSISTANT, content=answer),
        ][-HISTORY_TURNS * 2 :]


def _crew_outcome(instance_id: str, state: Any, with_question: bool = False) -> tuple[str | None, CrewResult]:
    status = state.runtime_status.name
    if status != FINISHED:
        detail = state.failure_details.message if state.failure_details else status
        raise RuntimeError(f"workflow {instance_id} {status}: {detail}")
    raw = _json_loads(state.serialized_output)
    # Crew parent workflow output, or fall back to single-agent AgentWorkflowOutput shape.
    if "crew_steps" in raw or raw.get("crew_decision") is not None:
        if raw.get("status") not in (None, "completed") or not raw.get("final_response"):
            raise RuntimeError(raw.get("error") or f"crew finished with status {raw.get('status')}")
        steps = raw.get("crew_steps") or []
        decision = raw.get("crew_decision") or _decision_from_steps(steps)
        answer = raw["final_response"]
        if steps and "## Final Crew Decision" not in answer:
            answer = format_crew_answer(decision, steps)
        log.info("crew turn done workflow=%s iterations=%s steps=%s", instance_id, raw.get("iterations"), len(steps))
        question = raw.get("prompt") if with_question else None
        if with_question and not question:
            try:
                question = _json_loads(state.serialized_input).get("prompt")
            except (TypeError, ValueError):
                question = None
        return question, CrewResult(answer=answer, crew_steps=steps, crew_decision=decision, prompt=question)

    out = AgentWorkflowOutput.from_dict(raw)
    if out.status != "completed" or not out.final_response:
        raise RuntimeError(out.error or f"agent finished with status {out.status}")
    log.info("turn done workflow=%s iterations=%s", instance_id, out.iterations)
    question = None
    if with_question:
        try:
            question = _json_loads(state.serialized_input)["task_config"]["description"]
        except (KeyError, TypeError, ValueError):
            try:
                question = _json_loads(state.serialized_input).get("prompt")
            except (TypeError, ValueError):
                pass
    return question, CrewResult(answer=out.final_response, crew_steps=[], crew_decision=out.final_response, prompt=question)


def _decision_from_steps(steps: list[dict[str, Any]]) -> str:
    if not steps:
        return ""
    return (steps[-1].get("output") or "").strip()


def _json_loads(s: str | None) -> dict[str, Any]:
    import json

    v = json.loads(s or "{}")
    return json.loads(v) if isinstance(v, str) else v
