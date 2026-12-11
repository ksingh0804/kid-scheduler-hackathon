"""Call every graph tool directly: no LLM, no API key, no Dapr.

    uv run tools-demo
"""

import json

from . import tools as t


def call(tool, **kwargs) -> None:
    print(f"\n━━ {tool.name}({json.dumps(kwargs)})")
    out = json.loads(tool.run(**kwargs))
    print(json.dumps(out, indent=2, ensure_ascii=False)[:1500])


def main() -> None:
    call(t.describe_graph)
    call(t.search_family_knowledge, query="authorized pickup traffic bridge", k=3)
    call(t.get_child_schedule, child="Maya")
    call(t.disruption_blast_radius, source="Elena Torres")
    call(t.find_backup_caregiver, child="Maya", activity="Maya U10 Soccer Practice")
    call(t.check_schedule_conflicts)
    call(t.past_disruptions, query="rainout")
    call(t.find_entities, query="piano", k=5)
    call(t.explore_neighborhood, id="venue-oakfield", include_docs=True)
    call(
        t.run_cypher,
        cypher="""MATCH (c:Child)-[:ENROLLED_IN]->(a:Activity)
                  RETURN c.name AS child, count(a) AS activities ORDER BY child""",
    )
    call(t.run_cypher, cypher="CREATE (:Hacker {name: 'nope'})")


if __name__ == "__main__":
    main()
