"""Benchmark the durable agent: speed and answer quality on known questions.

    uv run bench
    MODEL=openai/gpt-4.1-mini uv run bench
    REASONING_EFFORT=medium BENCH_RUNS=3 BENCH_ONLY=traffic,rainout uv run bench
"""

import asyncio
import os
import re
import time
import uuid

from . import llm
from .durable import DurableAgent
from .logs import setup_logging

QUESTIONS = [
    {
        "id": "traffic",
        "prompt": (
            "Elena Torres is stuck in Harbor Bridge traffic. What cascades for Maya's soccer "
            "day, who can pick her up, and what does the authorized-pickup policy say?"
        ),
        "expect": [r"Maya", r"Jordan", r"(?i)authorized", r"(?i)soccer|Oakfield", r"dis-201|Harbor Bridge"],
    },
    {
        "id": "rainout",
        "prompt": "If Oakfield rainouts, what is affected and how did we handle the last rainout?",
        "expect": [r"Leo|Maya", r"(?i)rainout|lightning", r"dis-202|Nana Ruth|Ruth"],
    },
    {
        "id": "backup",
        "prompt": "Who is an authorized backup to pick up Leo from swim if Priya is late?",
        "expect": [r"Casey", r"Leo", r"(?i)swim|Wave"],
    },
    {
        "id": "conflicts",
        "prompt": "Any schedule conflicts this week, and what happened with Maya's piano vs concert?",
        "expect": [r"Maya|piano|concert|dis-205"],
    },
]


async def run() -> None:
    runs = int(os.environ.get("BENCH_RUNS", "1"))
    only = os.environ.get("BENCH_ONLY")
    questions = [q for q in QUESTIONS if not only or q["id"] in only.split(",")]
    agent = DurableAgent()
    agent.start()
    effort = os.environ.get("REASONING_EFFORT", "low")
    print(f"\nmodel={llm.describe()} reasoning={effort}\n")
    print(f"{'question':<14} {'seconds':>8} {'score':>6}  missing")
    total, scores = 0.0, []
    try:
        for q in questions:
            for _ in range(runs):
                t0 = time.time()
                try:
                    answer = await agent.ask(q["prompt"], f"bench-{uuid.uuid4().hex[:8]}")
                except Exception as e:
                    answer = f"ERROR {e}"
                secs = time.time() - t0
                missing = [p for p in q["expect"] if not re.search(p, answer)]
                score = 1 - len(missing) / len(q["expect"])
                total += secs
                scores.append(score)
                print(f"{q['id']:<14} {secs:8.1f} {score:6.2f}  {', '.join(missing)}")
    finally:
        agent.shutdown()
    if scores:
        print(f"\navg {total/len(scores):.1f}s  score {sum(scores)/len(scores):.2f}")


def main() -> None:
    setup_logging()
    asyncio.run(run())


if __name__ == "__main__":
    main()
