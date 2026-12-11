# Bay Area Kids Events

Hackathon-ready **CrewAI + A2A companion agent** (`bay_area_kids_events` v0.2.0) that:

1. Discovers upcoming Bay Area / East Bay events for small kids (ages 2–8)
2. Hands off to **Kid Scheduler** over real A2A JSON-RPC (`message/send`) to check Maya, Leo & Sam for conflicts and caregiver coverage
3. Runs a **Diagrid durable human-in-the-loop** workflow that pauses on `wait_for_external_event("parent_approval")` until Mom (Priya) or Dad (Jordan) decides
4. Speaks **Nasiko chat** via `SendStreamingMessage` / `message/stream` SSE

## Quick start

```bash
uv sync
cp .env.example .env   # optional LLM + Diagrid vars
uv run serve           # http://0.0.0.0:8002  (PORT env overrides; Nasiko uses 8000)
```

| Variable | Default | Purpose |
|----------|---------|---------|
| `PORT` | `8002` locally / `8000` in Docker | HTTP listen port |
| `KID_SCHEDULER_URL` | `http://localhost:8001` | Local Kid Scheduler or Nasiko agent URL |
| `LLM_MODEL` / `MODEL` | `openai/gpt-6.1-terra` | CrewAI model (Nasiko `my-openai`) |
| `OPENAI_API_KEY` / `LITELLM_API_KEY` | unset | Enables CrewAI; without keys, deterministic local chat still works |
| `OPENAI_API_BASE` | unset | OpenAI-compatible base URL |
| `APPROVALS_PATH` | `data/approvals.json` | Override store; auto-falls back to `/dev/shm/...` on read-only FS |
| `DAPR_*` | unset | Diagrid Catalyst → **Durable (Diagrid)** mode |

## CrewAI tools

- `search_bay_area_kids_events`
- `check_event_with_kid_scheduler`
- `request_parent_approval` → durable `event_approval_workflow`
- `list_pending_approvals`

## Endpoints

| Path | Role |
|------|------|
| `GET /` | Presentation Web UI |
| `POST /` | A2A JSON-RPC `message/send`, `SendMessage`, `message/stream`, `SendStreamingMessage` |
| `GET /.well-known/agent.json` | Agent Card (`streaming: true`) |
| `GET /api/mode` | Durable vs Local + `crewai` / `hasLlm` |
| `GET /api/events` | Filterable catalog |
| `POST /api/propose` | Schedule check + parent-approval workflow |
| `POST /api/approvals/{id}/decide` | Approve / decline |

## Nasiko deploy

```bash
nasiko validate
nasiko upload
nasiko chat -a bay-area-kids-events --new "Find East Bay kids events this weekend and propose the best one"
```

`Dockerfile` installs with `uv sync --frozen --no-dev`, runs as `USER 65534`, `HOME=/tmp`, `PORT=8000`, `CMD ["serve"]` (no `uv run` at startup — read-only root FS safe).

## Tests

```bash
uv run pytest
```
