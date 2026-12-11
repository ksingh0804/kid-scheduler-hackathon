"""Natural-language handling for A2A message/send chat queries."""

from __future__ import annotations

import re
from typing import Any

from bay_area_kids_events.events import filter_events, format_event_blurb, rank_for_family
from bay_area_kids_events.workflow import ApprovalOrchestrator


REGION_ALIASES = {
    "east bay": "East Bay",
    "eastbay": "East Bay",
    "sf": "SF",
    "san francisco": "SF",
    "north bay": "North Bay",
    "peninsula": "Peninsula",
    "south bay": "South Bay",
}


def parse_filters(text: str) -> dict[str, Any]:
    lowered = text.lower()
    region = None
    for key, value in REGION_ALIASES.items():
        if key in lowered:
            region = value
            break

    weekend_only = "weekend" in lowered
    day = None
    for candidate in ("saturday", "sunday", "friday", "tuesday"):
        if candidate in lowered:
            day = candidate.capitalize()
            break

    max_drive = None
    drive_match = re.search(r"(\d+)\s*(?:min|minutes)?\s*(?:drive|from brentwood)?", lowered)
    if drive_match and ("drive" in lowered or "minutes" in lowered or "min" in lowered):
        max_drive = int(drive_match.group(1))

    age = None
    age_match = re.search(r"ages?\s*(\d+)|(\d+)\s*year", lowered)
    if age_match:
        age = int(age_match.group(1) or age_match.group(2))

    propose = any(
        phrase in lowered
        for phrase in ("propose", "approval", "approve", "best one", "request parent")
    )
    return {
        "region": region,
        "weekend_only": weekend_only,
        "day": day,
        "max_drive_minutes": max_drive,
        "age": age,
        "propose": propose,
    }


def handle_user_text(text: str, orchestrator: ApprovalOrchestrator) -> dict[str, Any]:
    from bay_area_kids_events.crew_agent import has_llm, run_crew_chat

    if has_llm():
        try:
            return run_crew_chat(text)
        except Exception as exc:  # noqa: BLE001 — never break A2A on LLM/tool failures
            fallback = _deterministic_handle(text, orchestrator)
            fallback["text"] = (
                f"(CrewAI unavailable: {exc})\n\n" + fallback["text"]
            )
            fallback["engine"] = "deterministic_fallback"
            return fallback

    return _deterministic_handle(text, orchestrator)


def _deterministic_handle(text: str, orchestrator: ApprovalOrchestrator) -> dict[str, Any]:
    filters = parse_filters(text)
    if filters["propose"] or "best" in text.lower():
        ranked = rank_for_family(
            region=filters["region"] or "East Bay",
            weekend_only=filters["weekend_only"] or filters["day"] in {None, "Saturday", "Sunday"},
            max_drive_minutes=filters["max_drive_minutes"] or 60,
            age=filters["age"] or 4,
        )
        if not ranked:
            ranked = filter_events(
                region=filters["region"],
                day=filters["day"],
                weekend_only=filters["weekend_only"],
                max_drive_minutes=filters["max_drive_minutes"],
                age=filters["age"],
            )
        if not ranked:
            return {
                "text": "I couldn't find a matching small-kid event with those filters.",
                "events": [],
                "approval": None,
                "engine": "deterministic",
            }
        best = ranked[0]
        approval = orchestrator.propose(best["id"], requested_by="a2a")
        return {
            "text": (
                f"Best match: {format_event_blurb(best)}. "
                f"I checked Kid Scheduler and started parent approval workflow "
                f"`{approval['workflow_id']}` (status {approval['status']})."
            ),
            "events": ranked[:5],
            "approval": approval,
            "engine": "deterministic",
        }

    events = filter_events(
        region=filters["region"],
        day=filters["day"],
        weekend_only=filters["weekend_only"],
        max_drive_minutes=filters["max_drive_minutes"],
        age=filters["age"],
    )
    if not events:
        events = rank_for_family()
    lines = [f"Found {len(events)} Bay Area kids events:"]
    for event in events[:8]:
        lines.append(f"- {format_event_blurb(event)} [{event['cost']}]")
    lines.append("Say 'propose the best one for approval' to start the durable parent-approval workflow.")
    return {"text": "\n".join(lines), "events": events, "approval": None, "engine": "deterministic"}
