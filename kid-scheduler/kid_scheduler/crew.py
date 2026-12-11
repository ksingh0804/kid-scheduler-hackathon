"""Three-agent Kid Scheduler CrewAI crew.

Agents (sequential Process):
  1. Schedule & Disruption Analyst  — schedules, aliases, blast radius, conflicts
  2. Caregiver & Policy Specialist  — backups, policies, past disruptions
  3. Family Logistics Coordinator   — final decision / action plan (no tools)

Diagrid's DaprWorkflowAgentRunner only wraps a *single* Agent, so durable mode
runs these three agent loops inside a parent workflow (see crew_workflow.py).
Local LLM mode uses a real CrewAI Crew with Process.sequential.
"""

from __future__ import annotations

import os
from typing import Any

from crewai import Agent, Crew, Process, Task

from . import llm
from .tools import (
    check_schedule_conflicts,
    describe_graph,
    disruption_blast_radius,
    explore_neighborhood,
    find_backup_caregiver,
    find_entities,
    get_child_schedule,
    past_disruptions,
    run_cypher,
    search_family_knowledge,
)

AGENT_NAME = os.environ.get("AGENT_NAME", "kid-scheduler")

FAMILY_ALIASES = (
    "Mom = Priya Okoro; Dad = Jordan Chen; Nana/Grandma = Nana Ruth Chen; "
    "Grandpa = Wei Okoro; Sitter = Casey Brooks. "
    "Tools accept those aliases literally — never guess who Mom/Dad is."
)

SCHEDULE_TOOLS = [
    get_child_schedule,
    disruption_blast_radius,
    check_schedule_conflicts,
    find_entities,
    explore_neighborhood,
]
POLICY_TOOLS = [
    find_backup_caregiver,
    search_family_knowledge,
    past_disruptions,
    describe_graph,
    run_cypher,
]
ALL_CREW_TOOLS = SCHEDULE_TOOLS + POLICY_TOOLS

CREW_ROSTER = [
    {
        "id": "schedule_analyst",
        "key": "schedule_analyst",
        "name": "Schedule & Disruption Analyst",
        "step": 1,
        "task_summary": (
            "Inspect affected schedules, resolve family aliases, trace blast radius, "
            "and flag overlaps/conflicts."
        ),
        "tools": [t.name for t in SCHEDULE_TOOLS],
        "max_iter": 5,
    },
    {
        "id": "caregiver_policy_specialist",
        "key": "caregiver_policy_specialist",
        "name": "Caregiver & Policy Specialist",
        "step": 2,
        "task_summary": (
            "Find authorized backups, retrieve school/venue policies (incl. Riverside "
            "late pickup), and check past disruption precedents."
        ),
        "tools": [t.name for t in POLICY_TOOLS],
        "max_iter": 5,
    },
    {
        "id": "logistics_coordinator",
        "key": "logistics_coordinator",
        "name": "Family Logistics Coordinator",
        "step": 3,
        "task_summary": (
            "Synthesize both specialists into a final crew decision and step-by-step "
            "action plan with citations. No new graph calls."
        ),
        "tools": [],
        "max_iter": 2,
    },
]


def create_schedule_analyst() -> Agent:
    return Agent(
        role="Schedule & Disruption Analyst",
        goal=(
            "Map which kids, activities and time slots are affected by a disruption, "
            "resolving Mom/Dad/Nana aliases from the graph and flagging conflicts."
        ),
        backstory=(
            f"You only analyze schedules and disruption blast radius. {FAMILY_ALIASES} "
            "Call get_child_schedule, disruption_blast_radius, check_schedule_conflicts, "
            "find_entities and explore_neighborhood. Be terse: bullet facts only, cite ids/names. "
            "Do NOT recommend backups or quote fee policies — that is another specialist's job."
        ),
        tools=SCHEDULE_TOOLS,
        llm=llm.model_name(),
        max_iter=5,
        allow_delegation=False,
        verbose=False,
    )


def create_caregiver_policy_specialist() -> Agent:
    return Agent(
        role="Caregiver & Policy Specialist",
        goal=(
            "Given the schedule analyst's findings, identify authorized backup caregivers "
            "and the exact school/venue policies and past precedents that apply."
        ),
        backstory=(
            f"You only handle caregivers, authorization and policies. {FAMILY_ALIASES} "
            "Use find_backup_caregiver, search_family_knowledge, past_disruptions, "
            "describe_graph and run_cypher. Prefer authorized + listed backup + no conflict. "
            "Always surface Riverside Late Pickup Procedure when school pickup is at risk. "
            "Be terse: ranked backups + policy bullets with citations. Do NOT write the final plan."
        ),
        tools=POLICY_TOOLS,
        llm=llm.model_name(),
        max_iter=5,
        allow_delegation=False,
        verbose=False,
    )


def create_logistics_coordinator() -> Agent:
    return Agent(
        role="Family Logistics Coordinator",
        goal=(
            "Deliver the final crew decision and a clear step-by-step action plan for parents, "
            "using only the two specialists' findings — never invent graph facts."
        ),
        backstory=(
            "You synthesize. You have NO tools — do not claim new lookups. "
            "Output: (1) affected pickups/activities, (2) ranked backup recommendation with "
            "authorization caveats, (3) applicable policies/fees, (4) exact citations from "
            "the specialists. Keep it demo-friendly and under ~250 words."
        ),
        tools=[],
        llm=llm.model_name(),
        max_iter=2,
        allow_delegation=False,
        verbose=False,
    )


def create_facade_agent() -> Agent:
    """Single Agent Diagrid registers for metadata; durable execution uses the crew workflow."""
    return Agent(
        role="Kid Scheduler 3-agent crew (Schedule Analyst → Policy Specialist → Logistics Coordinator)",
        goal=(
            "Coordinate family logistics for the Chen-Okoro household via a sequential "
            "three-agent crew over a Relate GraphRAG knowledge graph."
        ),
        backstory=(
            f"Facade for Diagrid agent metadata. Real turns run three specialists. {FAMILY_ALIASES}"
        ),
        tools=ALL_CREW_TOOLS,
        llm=llm.model_name(),
        max_iter=12,
        allow_delegation=False,
        verbose=False,
    )


# Back-compat alias used by durable runner / older imports
create_agent = create_facade_agent

EXPECTED_OUTPUT = (
    "Final crew decision with affected pickups, ranked backups, policies/fees, and citations."
)

SCHEDULE_EXPECTED = (
    "Bulleted schedule/disruption findings: affected kids & activities, blast radius, "
    "conflicts, resolved aliases (Mom/Dad/…). Cite graph names/ids."
)
POLICY_EXPECTED = (
    "Bulleted caregiver/policy findings: ranked authorized backups with caveats, "
    "applicable policies (incl. Riverside late pickup if relevant), past disruptions. Cite sources."
)
FINAL_EXPECTED = EXPECTED_OUTPUT


def build_tasks(prompt: str, agents: dict[str, Agent] | None = None) -> list[Task]:
    agents = agents or {
        "schedule_analyst": create_schedule_analyst(),
        "caregiver_policy_specialist": create_caregiver_policy_specialist(),
        "logistics_coordinator": create_logistics_coordinator(),
    }
    schedule_task = Task(
        description=(
            f"Parent question:\n{prompt}\n\n"
            "Analyze schedules and disruption impact only. Resolve family aliases from the graph. "
            "Return concise bullets the next specialist can use."
        ),
        expected_output=SCHEDULE_EXPECTED,
        agent=agents["schedule_analyst"],
    )
    policy_task = Task(
        description=(
            f"Parent question:\n{prompt}\n\n"
            "Using the Schedule & Disruption Analyst's findings (in context), identify authorized "
            "backups and applicable policies/precedents. Concise bullets only."
        ),
        expected_output=POLICY_EXPECTED,
        agent=agents["caregiver_policy_specialist"],
        context=[schedule_task],
    )
    final_task = Task(
        description=(
            f"Parent question:\n{prompt}\n\n"
            "Review both specialists' findings (in context) and produce the FINAL crew decision "
            "and step-by-step action plan. No new facts beyond their findings."
        ),
        expected_output=FINAL_EXPECTED,
        agent=agents["logistics_coordinator"],
        context=[schedule_task, policy_task],
    )
    return [schedule_task, policy_task, final_task]


def create_crew(prompt: str) -> tuple[Crew, list[Task], dict[str, Agent]]:
    agents = {
        "schedule_analyst": create_schedule_analyst(),
        "caregiver_policy_specialist": create_caregiver_policy_specialist(),
        "logistics_coordinator": create_logistics_coordinator(),
    }
    tasks = build_tasks(prompt, agents)
    crew = Crew(
        agents=list(agents.values()),
        tasks=tasks,
        process=Process.sequential,
        verbose=False,
    )
    return crew, tasks, agents


def agent_specs_for_durable() -> list[dict[str, Any]]:
    """Serializable agent specs for the durable parent workflow (built after llm.install)."""
    specs = []
    builders = [
        ("schedule_analyst", create_schedule_analyst, SCHEDULE_EXPECTED, 5),
        ("caregiver_policy_specialist", create_caregiver_policy_specialist, POLICY_EXPECTED, 5),
        ("logistics_coordinator", create_logistics_coordinator, FINAL_EXPECTED, 2),
    ]
    for key, builder, expected, max_iter in builders:
        agent = builder()
        tool_defs = []
        for tool in getattr(agent, "tools", []) or []:
            tool_defs.append(
                {
                    "name": _tool_name(tool),
                    "description": (getattr(tool, "description", None) or getattr(tool, "name", "") or "")[:800],
                    "parameters": _tool_params(tool),
                    "result_as_answer": bool(getattr(tool, "result_as_answer", False)),
                }
            )
        specs.append(
            {
                "key": key,
                "role": agent.role,
                "goal": agent.goal,
                "backstory": agent.backstory,
                "model": llm.model_name(),
                "tool_definitions": tool_defs,
                "max_iter": max_iter,
                "expected_output": expected,
                "task_summary": next(r["task_summary"] for r in CREW_ROSTER if r["key"] == key),
            }
        )
    return specs


def _tool_name(tool: Any) -> str:
    import re

    name = None
    if hasattr(tool, "func") and hasattr(tool.func, "__name__"):
        name = tool.func.__name__
    elif hasattr(tool, "name"):
        name = tool.name
    else:
        name = type(tool).__name__
    sanitized = re.sub(r"[^a-zA-Z0-9_-]", "_", str(name or "tool"))
    sanitized = re.sub(r"_+", "_", sanitized).strip("_")
    return sanitized or "tool"


def _tool_params(tool: Any) -> dict[str, Any] | None:
    schema = getattr(tool, "args_schema", None)
    if schema is None:
        return None
    try:
        if hasattr(schema, "model_json_schema"):
            return schema.model_json_schema()
        if hasattr(schema, "schema"):
            return schema.schema()
    except Exception:
        return None
    return None


def format_crew_answer(final: str, crew_steps: list[dict[str, Any]]) -> str:
    """Compact A2A / chat text: Crew Discussion + Final Crew Decision."""
    parts = ["## Crew Discussion"]
    for step in crew_steps:
        name = step.get("name") or step.get("role") or step.get("agent") or "Agent"
        parts.append(f"\n### {step.get('step', '?')}. {name}")
        summary = step.get("task_summary") or step.get("task") or ""
        if summary:
            parts.append(f"_{summary}_")
        out = (step.get("output") or "").strip()
        parts.append(out[:1200] + ("…" if len(out) > 1200 else ""))
    parts.append("\n## Final Crew Decision\n")
    parts.append((final or "").strip())
    return "\n".join(parts)


def crew_steps_from_task_outputs(
    tasks: list[Task], agents: dict[str, Agent], outputs: list[str]
) -> list[dict[str, Any]]:
    steps = []
    keys = list(agents.keys())
    for i, (key, task, output) in enumerate(zip(keys, tasks, outputs)):
        roster = next(r for r in CREW_ROSTER if r["key"] == key)
        agent = agents[key]
        steps.append(
            {
                "agent": key,
                "name": roster["name"],
                "role": agent.role,
                "step": roster["step"],
                "task": task.description.split("\n")[0][:200],
                "task_summary": roster["task_summary"],
                "output": output,
            }
        )
    return steps
