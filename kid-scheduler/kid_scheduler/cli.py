"""Ask the durable agent one question from the terminal.

    uv run ask "Elena is stuck in traffic — who can pick up Maya?"

Needs the same 4 DAPR_* values as the server (see .env.example). The turn runs
as a workflow on Diagrid; watch it under Monitor -> Workflows.
"""

import asyncio
import os
import sys
import uuid

from .durable import DurableAgent
from .logs import setup_logging

DEFAULT_PROMPT = (
    "Elena Torres is stuck in Harbor Bridge traffic. What cascades for Maya's soccer "
    "day, who can legally pick her up, and what does the authorized-pickup policy say?"
)


def main() -> None:
    setup_logging()
    prompt = " ".join(sys.argv[1:]).strip() or os.environ.get("PROMPT") or DEFAULT_PROMPT
    agent = DurableAgent()
    try:
        agent.start()
    except RuntimeError as e:
        sys.exit(f"\n✖ {e}")
    try:
        print(f"\n> {prompt}\n")
        print(asyncio.run(agent.ask(prompt, f"cli-{uuid.uuid4().hex[:8]}")))
    finally:
        agent.shutdown()


if __name__ == "__main__":
    main()
