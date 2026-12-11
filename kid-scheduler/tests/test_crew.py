"""3-agent CrewAI crew wiring — no Diagrid / LLM required for structure tests."""

from kid_scheduler.crew import (
    ALL_CREW_TOOLS,
    CREW_ROSTER,
    POLICY_TOOLS,
    SCHEDULE_TOOLS,
    agent_specs_for_durable,
    build_tasks,
    create_caregiver_policy_specialist,
    create_crew,
    create_facade_agent,
    create_logistics_coordinator,
    create_schedule_analyst,
    format_crew_answer,
)
from kid_scheduler.crew_workflow import CREW_WORKFLOW_NAME, kid_scheduler_crew_workflow
from kid_scheduler.durable import Runner, execute_tool_maybe_crash, call_llm_with_trace
from kid_scheduler.local_ask import offline_ask


def test_crew_roster_has_three_agents():
    assert len(CREW_ROSTER) == 3
    assert [r["key"] for r in CREW_ROSTER] == [
        "schedule_analyst",
        "caregiver_policy_specialist",
        "logistics_coordinator",
    ]


def test_agent_toolsets_are_distinct_and_non_overlapping():
    schedule = create_schedule_analyst()
    policy = create_caregiver_policy_specialist()
    coord = create_logistics_coordinator()

    s_names = {t.name for t in schedule.tools}
    p_names = {t.name for t in policy.tools}
    assert schedule.max_iter == 5
    assert policy.max_iter == 5
    assert coord.max_iter == 2
    assert coord.tools in ([], None) or list(coord.tools) == []
    assert s_names.isdisjoint(p_names)
    assert {t.name for t in SCHEDULE_TOOLS} == s_names
    assert {t.name for t in POLICY_TOOLS} == p_names
    assert len(ALL_CREW_TOOLS) == len(SCHEDULE_TOOLS) + len(POLICY_TOOLS)


def test_sequential_task_context_chaining():
    tasks = build_tasks("Mom is late Tuesday")
    assert len(tasks) == 3
    assert tasks[1].context == [tasks[0]]
    assert tasks[2].context == [tasks[0], tasks[1]]
    crew, built_tasks, agents = create_crew("Mom is late Tuesday")
    assert len(crew.agents) == 3
    assert len(built_tasks) == 3
    assert set(agents) == {
        "schedule_analyst",
        "caregiver_policy_specialist",
        "logistics_coordinator",
    }


def test_facade_agent_exposes_all_tools_for_diagrid_metadata():
    facade = create_facade_agent()
    assert {t.name for t in facade.tools} == {t.name for t in ALL_CREW_TOOLS}


def test_format_crew_answer_includes_discussion_and_decision():
    steps = [
        {"step": 1, "name": "Schedule & Disruption Analyst", "task_summary": "blast", "output": "Maya school hit"},
        {"step": 2, "name": "Caregiver & Policy Specialist", "task_summary": "policy", "output": "Dad backup"},
        {"step": 3, "name": "Family Logistics Coordinator", "task_summary": "final", "output": "Call Dad now"},
    ]
    text = format_crew_answer("Call Dad now", steps)
    assert "## Crew Discussion" in text
    assert "## Final Crew Decision" in text
    assert "Maya school hit" in text
    assert "Call Dad now" in text


def test_offline_ask_returns_crew_steps():
    out = offline_ask("Mom is stuck in traffic until 5:30 PM on Tuesday—which pickups are affected?")
    assert len(out["crew_steps"]) == 3
    assert out["crew_steps"][0]["agent"] == "schedule_analyst"
    assert out["crew_steps"][2]["agent"] == "logistics_coordinator"
    assert "Crew Discussion" in out["answer"]
    assert out["crew_decision"]


def test_durable_runner_registers_crew_workflow():
    registered = {"workflows": [], "activities": []}

    class FakeRuntime:
        def register_workflow(self, fn, name=None):
            registered["workflows"].append((fn, name or getattr(fn, "__name__", "?")))

        def register_activity(self, fn, name=None):
            registered["activities"].append((fn, name or getattr(fn, "__name__", "?")))

    class Stub:
        workflow_name = "kid-scheduler"

        def __init__(self):
            self._workflow_runtime = FakeRuntime()

    Runner._register_workflow_components(Stub())

    wf_names = [name for _, name in registered["workflows"]]
    assert CREW_WORKFLOW_NAME in wf_names
    assert "kid-scheduler" in wf_names
    assert kid_scheduler_crew_workflow in [fn for fn, _ in registered["workflows"]]
    act_names = {name for _, name in registered["activities"]}
    assert act_names == {"call_llm_activity", "execute_tool_activity"}
    assert call_llm_with_trace in [fn for fn, _ in registered["activities"]]
    assert execute_tool_maybe_crash in [fn for fn, _ in registered["activities"]]


def test_agent_specs_for_durable_shape(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    from kid_scheduler import llm

    llm.install()
    specs = agent_specs_for_durable()
    assert len(specs) == 3
    assert specs[0]["key"] == "schedule_analyst"
    assert specs[0]["tool_definitions"]
    assert specs[2]["key"] == "logistics_coordinator"
    assert specs[2]["tool_definitions"] == []
    assert specs[2]["max_iter"] == 2
