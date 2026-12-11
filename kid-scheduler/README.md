# Kid Scheduler

A presentable hackathon demo: a **CrewAI** agent that answers family logistics questions from a
**Neo4j Relate** knowledge graph (GraphRAG over one read-only `data/family.rl` file). It runs as a
crash-proof durable workflow on **Diagrid** and deploys on **Nasiko** (A2A). Locally it also serves a
polished **Web UI** at `/` that never dead-ends—even without API keys.

Fictional domain: the **Chen-Okoro** household (Maya 9, Leo 7, Sam 12), caregivers, activities,
venues, pickup policies, and past disruptions (traffic, rainouts, late clinic shifts).

> *"Elena is stuck on Harbor Bridge — what cascades for Maya's soccer day, who can legally pick her up, and what does school policy say?"*
>
> *"Oakfield just rainouted. What's affected, and how did we handle the last one?"*

```mermaid
flowchart LR
    you([Web UI / Nasiko / A2A]) --> nasiko[Nasiko gateway]
    diagrid[Diagrid durable workflows]
    subgraph proc [agent process]
        agent[CrewAI Kid Scheduler<br/>graph tools]
        engine[Relate engine]
        ui[Demo UI /]
    end
    nasiko --> agent
    you --> ui
    proc <-- checkpoints --> diagrid
    agent --> engine
    engine --> rl[(data/family.rl)]
```

---

## Quick local start (demo-first)

```bash
uv sync
uv run graph-build          # rebuild data/family.rl from seed + docs
uv run tools-demo           # every graph tool, no keys needed
uv run pytest -q
uv run serve                # http://localhost:8000  (UI + A2A)
```

Open **http://localhost:8000** — you should see:

| Mode badge | When | What works |
| --- | --- | --- |
| **Offline Graph Explorer Mode** | no LLM / no Diagrid | demo scenarios + graph inspector |
| **Local LLM Mode** | LLM key, no Diagrid | narrated answers via CrewAI |
| **Durable Mode** | Diagrid + LLM | full durable workflows + `#crash` |

```bash
cp .env.example .env
# optional: add OPENAI_API_KEY
# optional durable local: diagrid agent create kid-scheduler-dev --project default --wait
#                         uv run diagrid-env kid-scheduler-dev
```

---

## 2-minute hackathon demo script

1. **Open the UI** (`uv run serve` → http://localhost:8000). Point at the mode badge — start in Offline if keys aren't ready.
2. **Traffic scenario** — click *Driver stuck in traffic*. Show blast radius → Jordan as authorized backup → Riverside pickup policy → past `dis-201`.
3. **Rainout scenario** — click *Venue rainout cascade*. Show Oakfield activities + rainout policy + `dis-202` resolution.
4. **Conflict check** — click *Weekly conflict check*. Mention the piano vs concert history (`dis-205`).
5. **Inspector panel** — weekly schedule + node/relationship counts from `family.rl` + tool trace.
6. **Durable punchline** (if Diagrid + `CRASH_DEMO=1`): click *#crash durability demo*. Process dies mid-tool; Nasiko/Diagrid resumes; answer still lands. Look for `RECOVERY:` in logs.

---

## Graph model

```
(:Child)-[:ENROLLED_IN]->(:Activity)-[:AT_VENUE]->(:Venue)
(:Caregiver)-[:AUTHORIZED_FOR {canPickup,canDrive}]->(:Child)
(:Caregiver)-[:DRIVES|BACKUP_DRIVER_FOR]->(:Activity)
(:Caregiver)-[:AVAILABLE_SLOT]->(:Slot)
(:Policy)-[:COVERS]->(:Venue)
(:Disruption)-[:AFFECTED_ACTIVITY|AFFECTED_CHILD|CAUSED_BY|RESOLVED_BY]->(...)
(:Document)-[:HAS_CHUNK]->(:Chunk)-[:MENTIONS]->(:Entity)
```

Rebuild after editing `data/seed/entities.json` or `data/docs/**`:

```bash
uv run graph-build
```

Browse with Relate CLI (optional):

```bash
relate serve --database data/family.rl --read-only --bolt 7687 --http 7474 --auth neo4j:hackathon
```

---

## Deploy to Nasiko + Diagrid

Coding agents: follow [AGENTS.md](AGENTS.md). Humans: summary below.

1. **Sign in:** `nasiko auth login` and `diagrid login`. Connect free cluster if needed:
   `nasiko connect https://free.app.nasiko.com`
2. **Diagrid agent:** `diagrid agent create kid-scheduler --project default --wait`
3. **Package (tracked files only):** bump `version` in `AgentCard.json`, then
   `git archive --format=zip -o kid-scheduler.zip HEAD`
   Never `nasiko upload .` (it can zip `.env`).
4. **Upload:** `nasiko upload -n kid-scheduler kid-scheduler.zip` then `nasiko ps`
5. **Secrets:** `uv run nasiko-secrets kid-scheduler kid-scheduler --crash-demo`
6. **LLM config:** create/attach an OpenAI (or other) config; keep model in sync (`gpt-6.1-terra` default).
7. **Restart:** `nasiko stop <AGENT_ID> && nasiko start <AGENT_ID>`
8. **Chat:** `nasiko chat -a kid-scheduler --new "Elena is delayed — blast radius and backup for Maya soccer?"`

**Crash demo:** with `CRASH_DEMO=1`, ask a question containing `#crash`. Watch Diagrid Monitor → Workflows and `RECOVERY:` lines in `nasiko logs`.

Use a separate Diagrid app id for local runs (`kid-scheduler-dev`) so it doesn't steal the deployed agent's work.

---

## Project layout

| Path | Purpose |
| --- | --- |
| `kid_scheduler/` | Agent, tools, durable runner, A2A server, Web UI |
| `kid_scheduler/static/` | Demo UI (HTML/CSS/JS) |
| `data/seed/entities.json` | Structured family graph |
| `data/docs/` | Policies + disruption writeups |
| `data/family.rl` | Built Relate database (committed for instant demos) |
| `AgentCard.json` | A2A identity / skills |
| `Dockerfile` | Nasiko image (read-only FS safe) |

---

## Tests

```bash
uv run pytest -q
```

No cloud keys required. Covers graph tools, demo API, agent card, and UI/health endpoints.
