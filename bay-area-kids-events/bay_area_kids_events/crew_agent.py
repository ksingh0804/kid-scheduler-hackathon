"""CrewAI Event Scout agent with Bay Area kids tools."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from bay_area_kids_events.a2a_client import KidSchedulerClient
from bay_area_kids_events.tracectx import get_traceparent
from bay_area_kids_events.events import filter_events, format_event_blurb, get_event
from bay_area_kids_events.workflow import get_orchestrator

logger = logging.getLogger(__name__)

DEFAULT_LLM_MODEL = "openai/gpt-6.1-terra"


def llm_model() -> str:
    return (
        os.environ.get("LLM_MODEL")
        or os.environ.get("MODEL")
        or DEFAULT_LLM_MODEL
    ).strip()


def has_llm() -> bool:
    """True when Nasiko / local OpenAI-compatible credentials are present."""
    return bool(
        (os.environ.get("OPENAI_API_KEY") or "").strip()
        or (os.environ.get("LITELLM_API_KEY") or "").strip()
    )


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


# ---------------------------------------------------------------------------
# Tool implementations (also used by tests without spinning up an LLM)
# ---------------------------------------------------------------------------


def tool_search_bay_area_kids_events(
    region: str = "",
    max_drive_minutes: int = 60,
    age: int | None = None,
    day: str = "",
) -> str:
    """Filter the Bay Area small-kid event catalog."""
    events = filter_events(
        region=region or None,
        day=day or None,
        max_drive_minutes=max_drive_minutes if max_drive_minutes is not None else None,
        age=age,
    )
    payload = {
        "count": len(events),
        "events": [
            {
                "id": e["id"],
                "title": e["title"],
                "city": e["city"],
                "region": e["region"],
                "day": e["day"],
                "time_window": e["time_window"],
                "drive_minutes_from_brentwood": e["drive_minutes_from_brentwood"],
                "age_min": e["age_min"],
                "age_max": e["age_max"],
                "cost": e["cost"],
                "summary": e["summary"],
                "blurb": format_event_blurb(e),
            }
            for e in events
        ],
    }
    return _json(payload)


def tool_check_event_with_kid_scheduler(event_id: str) -> str:
    """Ask Kid Scheduler over A2A about conflicts and caregiver coverage."""
    event = get_event(event_id)
    if event is None:
        return _json({"ok": False, "error": f"Unknown event_id: {event_id}"})
    result = KidSchedulerClient().check_event(event)
    return _json(result)


def tool_request_parent_approval(event_id: str, requested_by: str = "crewai") -> str:
    """Start the Diagrid durable parent-approval workflow for an event."""
    event = get_event(event_id)
    if event is None:
        return _json({"ok": False, "error": f"Unknown event_id: {event_id}"})
    record = get_orchestrator().propose(event_id, requested_by=requested_by or "crewai")
    return _json(
        {
            "ok": True,
            "workflow_id": record.get("workflow_id"),
            "status": record.get("status"),
            "mode": record.get("mode"),
            "event_id": event_id,
            "event_title": event.get("title"),
            "scheduler_answer": (record.get("scheduler") or {}).get("answer"),
        }
    )


def tool_list_pending_approvals() -> str:
    """List parent-approval workflow requests and their statuses."""
    items = get_orchestrator().list_approvals()
    slim = [
        {
            "workflow_id": a.get("workflow_id"),
            "event_id": a.get("event_id"),
            "title": (a.get("event") or {}).get("title"),
            "status": a.get("status"),
            "mode": a.get("mode"),
            "updated_at": a.get("updated_at"),
        }
        for a in items
    ]
    return _json({"count": len(slim), "approvals": slim})


def build_crewai_tools() -> list[Any]:
    """Register CrewAI ``@tool`` wrappers around the deterministic helpers."""
    from crewai.tools import tool

    @tool("search_bay_area_kids_events")
    def search_bay_area_kids_events(
        region: str = "",
        max_drive_minutes: int = 60,
        age: int | None = None,
        day: str = "",
    ) -> str:
        """Filter Bay Area / East Bay small-kid events (ages 2–8) by region, drive time, age, and day."""
        return tool_search_bay_area_kids_events(
            region=region or "",
            max_drive_minutes=int(max_drive_minutes) if max_drive_minutes is not None else 60,
            age=int(age) if age is not None and str(age) != "" else None,
            day=day or "",
        )

    @tool("check_event_with_kid_scheduler")
    def check_event_with_kid_scheduler(event_id: str) -> str:
        """Call Kid Scheduler over A2A to check Maya, Leo, and Sam for conflicts and who can drive."""
        return tool_check_event_with_kid_scheduler(event_id)

    @tool("request_parent_approval")
    def request_parent_approval(event_id: str, requested_by: str = "crewai") -> str:
        """Start the Diagrid durable event_approval_workflow (pauses on parent_approval) and return workflow_id."""
        return tool_request_parent_approval(event_id, requested_by=requested_by or "crewai")

    @tool("list_pending_approvals")
    def list_pending_approvals() -> str:
        """Return current parent-approval requests and WAITING_FOR_PARENT_APPROVAL / APPROVED / DECLINED statuses."""
        return tool_list_pending_approvals()

    return [
        search_bay_area_kids_events,
        check_event_with_kid_scheduler,
        request_parent_approval,
        list_pending_approvals,
    ]


def build_llm() -> Any:
    """Build a CrewAI LLM from Nasiko-injected / local env vars."""
    from crewai import LLM

    api_key = (
        (os.environ.get("OPENAI_API_KEY") or "").strip()
        or (os.environ.get("LITELLM_API_KEY") or "").strip()
        or None
    )
    base_url = (
        (os.environ.get("OPENAI_API_BASE") or "").strip()
        or (os.environ.get("OPENAI_BASE_URL") or "").strip()
        or None
    )
    kwargs: dict[str, Any] = {"model": llm_model()}
    if api_key:
        kwargs["api_key"] = api_key
    if base_url:
        kwargs["base_url"] = base_url
    tp = get_traceparent()
    if tp:
        kwargs["default_headers"] = {"traceparent": tp}
    return LLM(**kwargs)


def build_event_scout_agent(*, tools: list[Any] | None = None) -> Any:
    from crewai import Agent

    return Agent(
        role="Bay Area Kids Event Scout",
        goal=(
            "Help caregivers find ages 2–8 Bay Area / East Bay events near Brentwood, "
            "check Maya/Leo/Sam with Kid Scheduler over A2A, and request durable parent approval."
        ),
        backstory=(
            "You are the Bay Area Kids Event Scout. You know family-friendly museums, zoos, "
            "storytimes, and parks across Brentwood, Walnut Creek, Livermore, Oakland, Berkeley, "
            "Sausalito, San Jose, and San Francisco. You always use your tools for catalog search, "
            "Kid Scheduler checks, and parent-approval workflows — never invent schedule data."
        ),
        tools=tools if tools is not None else build_crewai_tools(),
        llm=build_llm(),
        max_iter=5,
        allow_delegation=False,
        verbose=False,
    )


def run_crew_chat(user_text: str) -> dict[str, Any]:
    """Run a single CrewAI Task for the user message. Requires LLM credentials."""
    from crewai import Crew, Process, Task

    tools = build_crewai_tools()
    agent = build_event_scout_agent(tools=tools)
    task = Task(
        description=(
            "Answer the caregiver request below. Use tools when needed:\n"
            "1) search_bay_area_kids_events to find options\n"
            "2) check_event_with_kid_scheduler for schedule/caregiver conflicts\n"
            "3) request_parent_approval to start the Diagrid durable workflow "
            "(status WAITING_FOR_PARENT_APPROVAL)\n"
            "4) list_pending_approvals to report open requests\n\n"
            f"Caregiver request:\n{user_text}"
        ),
        expected_output=(
            "A clear, concise reply naming recommended events, any Kid Scheduler findings, "
            "and any parent-approval workflow_id / status."
        ),
        agent=agent,
    )
    crew = Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False)
    result = crew.kickoff()
    text = str(getattr(result, "raw", None) or result).strip()
    return {"text": text, "events": [], "approval": None, "engine": "crewai"}


def crew_tool_names() -> list[str]:
    return [
        "search_bay_area_kids_events",
        "check_event_with_kid_scheduler",
        "request_parent_approval",
        "list_pending_approvals",
    ]
