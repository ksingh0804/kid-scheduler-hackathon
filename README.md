# Kid Scheduler + Bay Area Kids Events

**Durable Multi-Agent Family Logistics with CrewAI, Neo4j Relate GraphRAG, Diagrid Workflows, and Nasiko A2A**

When one parent gets stuck in traffic, someone has to work out which kids are affected, who is authorized to pick them up, which backup driver can cover, and what the school's late-pickup rules are — and then get a parent's sign-off. This project does that with two cooperating agents:

| Folder | What it is |
|--------|------------|
| [`kid-scheduler/`](kid-scheduler/) | **Kid Scheduler v0.2.0** — a 3-agent **CrewAI** crew that answers family-logistics questions from an embedded **Neo4j Relate** GraphRAG knowledge graph (`data/family.rl`), run as a checkpointed **Diagrid** durable workflow. |
| [`bay-area-kids-events/`](bay-area-kids-events/) | **Bay Area Kids Events** (deployed as v0.2.3) — a **CrewAI Event Scout** that finds Bay Area events for small kids, asks Kid Scheduler over **A2A** for conflicts and drivers, and pauses on **Diagrid** until a parent approves or declines. |

Fictional domain: the **Chen-Okoro** household — Maya (9), Leo (7), Sam (12), parents Priya Okoro ("Mom") and Jordan Chen ("Dad"), caregivers, activities, venues, and pickup policies.

## Architecture

```mermaid
flowchart LR
    parent(["Parent or Judge<br/>Web UI / Nasiko Chat / A2A"])

    subgraph bake ["bay-area-kids-events (port 8002)"]
        ui2["Web UI"]
        scout["CrewAI Event Scout<br/>search_bay_area_kids_events<br/>check_event_with_kid_scheduler<br/>request_parent_approval"]
        appr["Diagrid event_approval_workflow<br/>waits for parent_approval event"]
    end

    subgraph ks ["kid-scheduler (port 8001)"]
        ui1["Web UI"]
        crewflow["Diagrid kid_scheduler_crew_workflow<br/>checkpointed steps + crash recovery"]
        a1["1. Schedule and Disruption Analyst"]
        a2["2. Caregiver and Policy Specialist"]
        a3["3. Family Logistics Coordinator"]
        relate_db[("Neo4j Relate GraphRAG<br/>data/family.rl")]
    end

    parent --> ui2
    parent --> ui1
    ui2 --> scout
    scout -->|"A2A JSON-RPC conflict check"| crewflow
    scout --> appr
    appr -->|"Approve as Mom/Dad or Decline"| parent
    ui1 --> crewflow
    crewflow --> a1 --> a2 --> a3
    a1 -. "graph tools" .-> relate_db
    a2 -. "graph tools" .-> relate_db
    a3 -->|"Final Crew Decision"| parent
```

**Kid Scheduler (`localhost:8001`)**
- 3-agent CrewAI crew, sequential: **Schedule & Disruption Analyst** → **Caregiver & Policy Specialist** → **Family Logistics Coordinator**.
- Every LLM call and Relate graph tool call is a checkpointed step of the Diagrid parent workflow `kid_scheduler_crew_workflow`. With `CRASH_DEMO=1`, appending `#crash` kills the process mid-question and the workflow resumes from the last completed step.
- The UI shows the step-by-step **Crew Discussion** plus the **Final Crew Decision**.

**Bay Area Kids Events (`localhost:8002`)**
- **CrewAI Event Scout** searches a catalog of Bay Area / East Bay events for small kids.
- Hands the pick to Kid Scheduler over real **A2A JSON-RPC** to check schedule conflicts and caregiver coverage.
- Starts the Diagrid `event_approval_workflow`, which waits durably on `wait_for_external_event("parent_approval")` until Mom (Priya) or Dad (Jordan) clicks **Approve** or **Decline**.
- Supports Nasiko chat via `SendStreamingMessage` / `message/stream`, forwards the W3C `traceparent` header on LLM calls, and runs on Nasiko's read-only, non-root container runtime.

## Quickstart (local)

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12. Copy each app's `.env.example` to `.env` and fill in your own LLM + Diagrid (`DAPR_*`) values for Durable Mode; without them the apps fall back to local/offline modes.

**Terminal 1 — Kid Scheduler (port 8001)**
```bash
cd kid-scheduler
uv sync
uv run graph-build
PORT=8001 uv run serve      # http://localhost:8001
```

**Terminal 2 — Bay Area Kids Events (port 8002)**
```bash
cd bay-area-kids-events
uv sync
PORT=8002 uv run serve      # http://localhost:8002  (KID_SCHEDULER_URL defaults to http://localhost:8001)
```

Check modes:
```bash
curl -s http://localhost:8001/api/mode   # "durable": true
curl -s http://localhost:8002/api/mode   # "durable": true, "crewai": true, "kid_scheduler": {"ok": true}
```

## Tests

```bash
cd kid-scheduler && uv run pytest -q          # 41 passed
cd ../bay-area-kids-events && uv run pytest -q # 49 passed
```
**90 passing tests** in total.

## Deployed on Nasiko (A2A)

| App | Version | Agent ID | A2A Endpoint (authenticated) |
|-----|---------|----------|------------------------------|
| `kid-scheduler-ui` | v0.2.0 | `39af2a5c-beef-4194-a486-4deca19ac14b` | `https://free.app.nasiko.com/api/agents/39af2a5c-beef-4194-a486-4deca19ac14b/` |
| `bay-area-kids-events` | v0.2.3 | `0d29809f-bc5b-4bd2-ae4d-bca44ea96c44` | `https://free.app.nasiko.com/api/agents/0d29809f-bc5b-4bd2-ae4d-bca44ea96c44/` |

Both agents are deployed on [Nasiko](https://free.app.nasiko.com) in Diagrid Durable Mode. Their `/api/agents/...` URLs are authenticated **A2A JSON-RPC endpoints** (invoked via `nasiko chat` or the Nasiko console, not opened directly in a browser). To try the interactive Web UIs directly, run the local quickstart above (`http://localhost:8001` and `http://localhost:8002`).

## Built with

- **CrewAI** — multi-agent crews and tool calling
- **Neo4j Relate** — embedded, read-only GraphRAG database (`.rl`) with Cypher + full-text search
- **Diagrid (Dapr Workflows)** — durable checkpointing, crash recovery, human-in-the-loop external events
- **Nasiko** — A2A agent hosting, chat, and token/cost observability
