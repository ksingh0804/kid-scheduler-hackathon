"""Non-durable ask paths for the local Web UI.

- Offline: keyword → graph tools, shaped as synthetic crew_steps (no LLM).
- Local LLM: real 3-agent CrewAI Crew (Process.sequential).
"""

from __future__ import annotations

import re
from typing import Any

from .crew import CREW_ROSTER, create_crew, format_crew_answer
from .demo_api import run_tool


def offline_ask(prompt: str) -> dict[str, Any]:
    p = prompt.lower()
    schedule_tools: list[dict[str, Any]] = []
    policy_tools: list[dict[str, Any]] = []

    if any(w in p for w in ("conflict", "overlap", "double-book", "double book")):
        schedule_tools.append(run_tool("check_schedule_conflicts", {}))
        schedule_tools.append(run_tool("get_child_schedule", {"child": ""}))
        policy_tools.append(run_tool("past_disruptions", {"query": "schedule conflict", "k": 3}))
    elif any(w in p for w in ("rainout", "lightning", "venue clos", "oakfield")):
        schedule_tools.append(run_tool("disruption_blast_radius", {"source": "Oakfield Soccer Complex"}))
        schedule_tools.append(run_tool("check_schedule_conflicts", {}))
        policy_tools.append(run_tool("search_family_knowledge", {"query": "rainout lightning Oakfield", "k": 3}))
        policy_tools.append(run_tool("past_disruptions", {"query": "rainout", "k": 3}))
    elif any(w in p for w in ("traffic", "delayed", "late", "backup", "pick up", "pickup", "elena", "mom", "dad")):
        if "mom" in p or "mother" in p:
            who = "Mom"
        elif "dad" in p or "father" in p:
            who = "Dad"
        elif "elena" in p:
            who = "Elena Torres"
        elif "casey" in p or "sitter" in p:
            who = "Casey"
        else:
            who = "Mom"
        child = "Maya" if "maya" in p else ("Leo" if "leo" in p else ("Sam" if "sam" in p else ""))
        schedule_tools.append(run_tool("disruption_blast_radius", {"source": who}))
        schedule_tools.append(run_tool("get_child_schedule", {"child": child or "Maya"}))
        schedule_tools.append(run_tool("check_schedule_conflicts", {}))
        policy_tools.append(
            run_tool("find_backup_caregiver", {"child": child or "Maya", "activity": "Maya School Day"})
        )
        if child == "Leo" or "leo" in p:
            policy_tools.append(run_tool("find_backup_caregiver", {"child": "Leo", "activity": "Leo School Day"}))
        policy_tools.append(run_tool("search_family_knowledge", {"query": "school late pickup Riverside", "k": 3}))
        policy_tools.append(run_tool("past_disruptions", {"query": "traffic", "k": 3}))
    elif any(w in p for w in ("schedule", "week", "when is", "what time")):
        child = ""
        for name in ("Maya", "Leo", "Sam"):
            if name.lower() in p:
                child = name
                break
        schedule_tools.append(run_tool("get_child_schedule", {"child": child}))
        policy_tools.append(run_tool("describe_graph", {}))
    else:
        schedule_tools.append(run_tool("get_child_schedule", {"child": ""}))
        schedule_tools.append(run_tool("find_entities", {"query": prompt, "k": 5}))
        policy_tools.append(run_tool("search_family_knowledge", {"query": prompt, "k": 4}))

    schedule_out = _offline_specialist_summary("Schedule & Disruption Analyst", schedule_tools)
    policy_out = _offline_specialist_summary("Caregiver & Policy Specialist", policy_tools)
    final = _offline_coordinator(prompt, schedule_out, policy_out)
    crew_steps = [
        {
            "agent": CREW_ROSTER[0]["key"],
            "name": CREW_ROSTER[0]["name"],
            "role": CREW_ROSTER[0]["name"],
            "step": 1,
            "task": "Offline schedule/disruption tool pass",
            "task_summary": CREW_ROSTER[0]["task_summary"],
            "output": schedule_out,
        },
        {
            "agent": CREW_ROSTER[1]["key"],
            "name": CREW_ROSTER[1]["name"],
            "role": CREW_ROSTER[1]["name"],
            "step": 2,
            "task": "Offline caregiver/policy tool pass",
            "task_summary": CREW_ROSTER[1]["task_summary"],
            "output": policy_out,
        },
        {
            "agent": CREW_ROSTER[2]["key"],
            "name": CREW_ROSTER[2]["name"],
            "role": CREW_ROSTER[2]["name"],
            "step": 3,
            "task": "Offline final crew decision",
            "task_summary": CREW_ROSTER[2]["task_summary"],
            "output": final,
        },
    ]
    answer = format_crew_answer(final, crew_steps)
    answer += "\n\n_Offline Graph Explorer — add an LLM key for narrated specialists; Diagrid for Durable Mode + `#crash`._"
    return {
        "answer": answer,
        "crew_steps": crew_steps,
        "crew_decision": final,
        "trace": schedule_tools + policy_tools,
        "roster": CREW_ROSTER,
    }


def _offline_specialist_summary(title: str, tools: list[dict[str, Any]]) -> str:
    lines = [f"{title} (offline tool results):"]
    for step in tools:
        tool = step.get("tool", "?")
        if step.get("error"):
            lines.append(f"- {tool}: error — {step['error']}")
        else:
            lines.append(f"- {tool}: {str(step.get('result'))[:420]}")
    return "\n".join(lines)


def _offline_coordinator(prompt: str, schedule_out: str, policy_out: str) -> str:
    return (
        f"Final crew decision for: {prompt}\n\n"
        "1) Affected pickups/activities — see Schedule Analyst findings.\n"
        "2) Ranked backups / authorization — see Policy Specialist findings "
        "(prefer Dad/Jordan or Nana when Mom is delayed for school).\n"
        "3) Policies/fees — Riverside Late Pickup Procedure when school pickup slips past 15:25/15:40.\n"
        "4) Citations — tool results above from data/family.rl.\n\n"
        f"[Analyst]\n{schedule_out[:500]}\n\n[Policy]\n{policy_out[:500]}"
    )


def local_llm_ask(prompt: str) -> dict[str, Any]:
    """Run the real 3-agent CrewAI Crew without Diagrid."""
    from . import llm

    llm.install()
    crew, tasks, agents = create_crew(prompt)
    result = crew.kickoff()
    # Prefer per-task outputs when CrewAI exposes them.
    outputs: list[str] = []
    task_outputs = getattr(result, "tasks_output", None) or getattr(result, "tasks_outputs", None)
    if task_outputs:
        for to in task_outputs:
            outputs.append(str(getattr(to, "raw", None) or getattr(to, "output", None) or to))
    while len(outputs) < len(tasks):
        # Fallback: only final raw available
        outputs.append(str(getattr(result, "raw", None) or result) if len(outputs) == len(tasks) - 1 else "(see final)")
    # If we only got the final, still build three steps with placeholders for earlier.
    if len(outputs) == 1 and len(tasks) == 3:
        outputs = ["(specialist output not exposed by CrewAI result)", "(specialist output not exposed by CrewAI result)", outputs[0]]

    from .crew import crew_steps_from_task_outputs

    # Re-read task.output if present on Task objects after kickoff
    for i, task in enumerate(tasks):
        out = getattr(task, "output", None)
        if out is not None:
            text = str(getattr(out, "raw", None) or getattr(out, "exported_output", None) or out)
            if text.strip():
                outputs[i] = text

    crew_steps = crew_steps_from_task_outputs(tasks, agents, outputs)
    final = outputs[-1] if outputs else str(getattr(result, "raw", None) or result)
    return {
        "answer": format_crew_answer(final, crew_steps),
        "crew_steps": crew_steps,
        "crew_decision": final,
        "trace": [{"note": "local 3-agent CrewAI Crew (Process.sequential, non-durable)"}],
        "roster": CREW_ROSTER,
    }


def looks_like_cypher(prompt: str) -> bool:
    return bool(re.match(r"^\s*(MATCH|CALL|RETURN)\b", prompt, re.I))
