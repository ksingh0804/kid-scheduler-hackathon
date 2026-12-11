"""Parent Dapr workflow: run the 3 Kid Scheduler agents sequentially.

Diagrid's `DaprWorkflowAgentRunner` only wraps a single CrewAI Agent. This
workflow keeps every LLM/tool call as a durable activity (same call_llm /
execute_tool activities) while chaining three agent loops so each specialist
appears as checkpointed steps under one Diagrid workflow instance.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Generator

from dapr.ext.workflow import DaprWorkflowContext, RetryPolicy
from diagrid.agent.crewai import workflow as crewai_workflow
from diagrid.agent.crewai.models import (
    AgentConfig,
    CallLlmInput,
    CallLlmOutput,
    ExecuteToolInput,
    ExecuteToolOutput,
    Message,
    MessageRole,
    TaskConfig,
    ToolDefinition,
)

CREW_WORKFLOW_NAME = "kid_scheduler_crew_workflow"


def _agent_config_from_spec(spec: dict[str, Any]) -> AgentConfig:
    return AgentConfig(
        role=spec["role"],
        goal=spec["goal"],
        backstory=spec["backstory"],
        model=spec["model"],
        tool_definitions=[ToolDefinition.from_dict(td) for td in spec.get("tool_definitions", [])],
        max_iter=int(spec.get("max_iter", 5)),
        verbose=False,
        allow_delegation=False,
    )


def kid_scheduler_crew_workflow(
    ctx: DaprWorkflowContext, input_data: dict[str, Any]
) -> Generator[Any, Any, Any]:
    """Durable 3-agent crew: schedule → policy → coordinator."""
    prompt = (input_data.get("prompt") or "").strip()
    session_id = input_data.get("session_id") or "crew"
    platform_context = (input_data.get("context") or "").strip()
    agent_specs = input_data.get("agent_specs") or []
    if len(agent_specs) < 3:
        return {
            "final_response": None,
            "crew_steps": [],
            "messages": [],
            "iterations": 0,
            "status": "error",
            "error": "crew workflow needs 3 agent_specs",
            "prompt": prompt,
        }

    retry_policy = RetryPolicy(
        max_number_of_attempts=3,
        first_retry_interval=timedelta(seconds=1),
        backoff_coefficient=2.0,
        max_retry_interval=timedelta(seconds=30),
    )

    crew_steps: list[dict[str, Any]] = []
    prior_outputs: list[str] = []
    total_iters = 0

    for idx, spec in enumerate(agent_specs[:3]):
        if idx == 0:
            description = (
                f"Parent question:\n{prompt}\n\n"
                + (f"Platform context:\n{platform_context}\n\n" if platform_context else "")
                + "Analyze schedules and disruption impact only. Resolve family aliases from the graph. "
                "Return concise bullets the next specialist can use."
            )
        elif idx == 1:
            description = (
                f"Parent question:\n{prompt}\n\n"
                f"Schedule & Disruption Analyst findings:\n{prior_outputs[0]}\n\n"
                "Using those findings, identify authorized backups and applicable policies/precedents. "
                "Concise bullets only."
            )
        else:
            description = (
                f"Parent question:\n{prompt}\n\n"
                f"Schedule & Disruption Analyst findings:\n{prior_outputs[0]}\n\n"
                f"Caregiver & Policy Specialist findings:\n{prior_outputs[1]}\n\n"
                "Produce the FINAL crew decision and step-by-step action plan. "
                "No new facts beyond their findings."
            )

        agent_config = _agent_config_from_spec(spec)
        task_config = TaskConfig(
            description=description,
            expected_output=spec.get("expected_output") or "Concise grounded findings.",
        )
        messages: list[Message] = [
            Message(
                role=MessageRole.USER,
                content=(
                    f"Please complete the following task:\n\n{task_config.description}\n\n"
                    f"Expected output: {task_config.expected_output}"
                ),
            )
        ]
        max_iterations = agent_config.max_iter
        iteration = 0
        agent_output: str | None = None
        agent_error: str | None = None

        while iteration < max_iterations:
            llm_output_data = yield ctx.call_activity(
                crewai_workflow.call_llm_activity,
                input=CallLlmInput(
                    agent_config=agent_config,
                    task_config=task_config,
                    messages=messages,
                ).to_dict(),
                retry_policy=retry_policy,
            )
            llm_output = CallLlmOutput.from_dict(llm_output_data)
            if llm_output.error:
                agent_error = llm_output.error
                break
            messages.append(llm_output.message)
            if llm_output.is_final:
                agent_output = llm_output.message.content
                iteration += 1
                break
            for tool_call in llm_output.message.tool_calls:
                tool_output_data = yield ctx.call_activity(
                    crewai_workflow.execute_tool_activity,
                    input=ExecuteToolInput(
                        tool_call=tool_call,
                        agent_role=agent_config.role,
                        session_id=session_id,
                    ).to_dict(),
                    retry_policy=retry_policy,
                )
                tool_output = ExecuteToolOutput.from_dict(tool_output_data)
                tr = tool_output.tool_result
                if tr.error:
                    content = f"Error: {tr.error}"
                elif tr.result is not None:
                    content = str(tr.result)
                else:
                    content = ""
                messages.append(
                    Message(
                        role=MessageRole.TOOL,
                        content=content,
                        tool_call_id=tr.tool_call_id,
                        name=tr.tool_name,
                    )
                )
                if tool_output.result_as_answer:
                    agent_output = str(tool_output.tool_result.result)
                    break
            if agent_output is not None:
                iteration += 1
                break
            iteration += 1

        total_iters += iteration
        if not agent_output:
            return {
                "final_response": None,
                "crew_steps": crew_steps,
                "messages": [m.to_dict() for m in messages],
                "iterations": total_iters,
                "status": "error",
                "error": agent_error or f"agent {spec.get('key')} failed",
                "prompt": prompt,
            }

        prior_outputs.append(agent_output)
        crew_steps.append(
            {
                "agent": spec.get("key"),
                "name": spec.get("role"),
                "role": spec.get("role"),
                "step": idx + 1,
                "task": description.split("\n")[0][:200],
                "task_summary": spec.get("task_summary") or "",
                "output": agent_output,
            }
        )

    final = prior_outputs[-1]
    from .crew import format_crew_answer

    return {
        "final_response": format_crew_answer(final, crew_steps),
        "crew_decision": final,
        "crew_steps": crew_steps,
        "messages": [],
        "iterations": total_iters,
        "status": "completed",
        "prompt": prompt,
    }
