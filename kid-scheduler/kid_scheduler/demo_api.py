"""Local demo helpers: mode detection, offline tool runners, canned scenarios.

Used by the Web UI so the stage demo never dead-ends without OpenAI/Diagrid.
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

from . import db
from .durable import REQUIRED_ENV, missing_env
from .crew import CREW_ROSTER
from .tools import (
    check_schedule_conflicts,
    describe_graph,
    disruption_blast_radius,
    find_backup_caregiver,
    find_entities,
    get_child_schedule,
    past_disruptions,
    run_cypher,
    search_family_knowledge,
)

TOOL_RUNNERS: dict[str, Callable[..., str]] = {
    "search_family_knowledge": search_family_knowledge.run,
    "get_child_schedule": get_child_schedule.run,
    "disruption_blast_radius": disruption_blast_radius.run,
    "find_backup_caregiver": find_backup_caregiver.run,
    "check_schedule_conflicts": check_schedule_conflicts.run,
    "past_disruptions": past_disruptions.run,
    "describe_graph": describe_graph.run,
    "find_entities": find_entities.run,
    "run_cypher": run_cypher.run,
}


DEMO_SCENARIOS = [
    {
        "id": "traffic-backup",
        "title": "Mom stuck in traffic (Tue)",
        "blurb": "Mom delayed until 5:30 → Tuesday pickups, authorized cover, school late-pickup policy.",
        "prompt": (
            "Mom is stuck in traffic until 5:30 PM on Tuesday—which pickups are affected, "
            "who is authorized to cover, and what's the school's late-pickup policy?"
        ),
        "offlineTools": [
            {"tool": "disruption_blast_radius", "args": {"source": "Mom"}},
            {"tool": "find_backup_caregiver", "args": {"child": "Maya", "activity": "Maya School Day"}},
            {"tool": "find_backup_caregiver", "args": {"child": "Leo", "activity": "Leo School Day"}},
            {"tool": "search_family_knowledge", "args": {"query": "school late pickup procedure Riverside", "k": 3}},
            {"tool": "get_child_schedule", "args": {"child": ""}},
        ],
    },
    {
        "id": "rainout",
        "title": "Venue rainout cascade",
        "blurb": "Oakfield lightning rainout → who is affected and last playbook.",
        "prompt": (
            "Oakfield Soccer Complex just posted a lightning rainout. What activities and "
            "kids are affected, which policies apply, and how did we handle the last rainout?"
        ),
        "offlineTools": [
            {"tool": "disruption_blast_radius", "args": {"source": "Oakfield Soccer Complex"}},
            {"tool": "search_family_knowledge", "args": {"query": "rainout lightning Oakfield", "k": 3}},
            {"tool": "past_disruptions", "args": {"query": "rainout", "k": 3}},
        ],
    },
    {
        "id": "conflicts",
        "title": "Weekly conflict check",
        "blurb": "Scan the week for child overlaps and driver double-books.",
        "prompt": (
            "Run a weekly schedule conflict check for the Chen-Okoro family. Call out any "
            "child overlaps or driver double-bookings, and mention the fall concert piano "
            "conflict we already resolved."
        ),
        "offlineTools": [
            {"tool": "check_schedule_conflicts", "args": {}},
            {"tool": "get_child_schedule", "args": {"child": ""}},
            {"tool": "past_disruptions", "args": {"query": "schedule conflict piano", "k": 3}},
        ],
    },
    {
        "id": "crash",
        "title": "#crash durability demo",
        "blurb": "Needs Durable Mode + CRASH_DEMO=1. Same question recovers after restart.",
        "prompt": (
            "#crash Mom is stuck in traffic Tuesday — blast radius, backups, and school late-pickup policy?"
        ),
        "offlineTools": [
            {"tool": "disruption_blast_radius", "args": {"source": "Mom"}},
            {"tool": "find_backup_caregiver", "args": {"child": "Maya", "activity": "Maya School Day"}},
            {"tool": "search_family_knowledge", "args": {"query": "Riverside late pickup", "k": 2}},
        ],
        "requiresDurable": True,
    },
]


def detect_mode() -> dict[str, Any]:
    has_llm = bool(
        os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("OLLAMA_ENDPOINT")
    )
    missing = missing_env()
    durable = not missing
    if durable and has_llm:
        mode = "durable"
        label = "Durable Mode"
        detail = (
            "Diagrid connected and an LLM key is present. "
            "Chat runs the 3-agent crew as a durable parent workflow."
        )
    elif has_llm:
        mode = "local-llm"
        label = "Local LLM Mode"
        detail = (
            "LLM key present, but Diagrid env is incomplete "
            f"(missing {', '.join(missing) if missing else 'unknown'}). "
            "Chat runs a local 3-agent CrewAI Crew without durable checkpoints."
        )
    else:
        mode = "offline"
        label = "Offline Graph Explorer Mode"
        detail = (
            "No LLM key and/or no Diagrid. Demo scenarios still run the 3-agent crew "
            "pipeline offline against data/family.rl."
        )
    return {
        "mode": mode,
        "label": label,
        "detail": detail,
        "hasLlm": has_llm,
        "durable": durable,
        "missingDiagrid": missing,
        "requiredDiagrid": list(REQUIRED_ENV),
        "crashDemo": os.environ.get("CRASH_DEMO", "").lower() in ("1", "true", "yes"),
        "graphPath": str(db.GRAPH_PATH),
        "agentName": os.environ.get("AGENT_NAME", "kid-scheduler"),
        "crew": CREW_ROSTER,
    }


def graph_stats() -> dict[str, Any]:
    labels = db.read(
        """MATCH (n) UNWIND labels(n) AS label
           WITH label, count(*) AS count
           WHERE label <> 'Entity'
           RETURN label, count ORDER BY label"""
    )
    patterns = db.read(
        """MATCH (a)-[r]->(b)
           WITH [x IN labels(a) WHERE x <> 'Entity'][0] AS from, type(r) AS rel,
                [x IN labels(b) WHERE x <> 'Entity'][0] AS to
           RETURN from, rel, to, count(*) AS count ORDER BY count DESC""",
        limit=40,
    )
    nodes = db.read("MATCH (n) RETURN count(n) AS n")[0]["n"]
    rels = db.read("MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
    return {"nodes": nodes, "relationships": rels, "labels": labels, "patterns": patterns}


def family_schedule() -> dict[str, Any]:
    raw = json.loads(get_child_schedule.run(child=""))
    return raw


def run_tool(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in TOOL_RUNNERS:
        return {"error": f"Unknown tool {name}", "tools": sorted(TOOL_RUNNERS)}
    try:
        out = TOOL_RUNNERS[name](**(args or {}))
        parsed = json.loads(out) if isinstance(out, str) else out
        return {"tool": name, "args": args or {}, "result": parsed}
    except Exception as e:
        return {"tool": name, "args": args or {}, "error": str(e)}


def run_scenario_offline(scenario_id: str) -> dict[str, Any]:
    scenario = next((s for s in DEMO_SCENARIOS if s["id"] == scenario_id), None)
    if not scenario:
        return {"error": f"Unknown scenario {scenario_id}"}
    from .local_ask import offline_ask

    result = offline_ask(scenario["prompt"])
    result["scenario"] = scenario
    result["mode"] = detect_mode()
    return result


def _summarize_result(tool: str, result: dict[str, Any]) -> str:
    if tool == "disruption_blast_radius":
        if "directImpact" in result:
            acts = [r.get("activity") for r in result.get("directImpact") or []]
            return f"driver impacts {', '.join(acts) or 'none'}; past={len(result.get('pastDisruptions') or [])}"
        if "affectedActivities" in result:
            return f"{len(result.get('affectedActivities') or [])} activities; {len(result.get('policies') or [])} policies"
        return json.dumps(result, default=str)[:240]
    if tool == "find_backup_caregiver":
        names = [c.get("name") for c in (result.get("candidates") or [])[:3]]
        return f"top backups: {', '.join(names) or 'none'}"
    if tool == "search_family_knowledge":
        docs = [h.get("document") for h in (result.get("hits") or [])[:3]]
        return f"docs: {', '.join(docs) or 'none'}"
    if tool == "past_disruptions":
        titles = [d.get("id") for d in (result.get("disruptions") or [])[:4]]
        return f"{', '.join(titles) or 'none'}"
    if tool == "check_schedule_conflicts":
        return (
            f"child overlaps={len(result.get('childOverlaps') or [])}, "
            f"driver doubles={len(result.get('driverDoubleBooks') or [])}"
        )
    if tool == "get_child_schedule":
        return f"{result.get('count', 0)} activities"
    return json.dumps(result, default=str)[:240]
