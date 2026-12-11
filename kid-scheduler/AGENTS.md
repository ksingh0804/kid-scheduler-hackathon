# AGENTS.md: guide for coding agents

You're helping someone at the hackathon run, change or deploy **Kid Scheduler**. Read this first;
`README.md` is the human walkthrough, `BUILD_NOTES.md` explains why the durable/A2A code looks the
way it does (inherited from the starter).

**What it is:** a CrewAI agent (`kid_scheduler/`) that answers family-logistics questions from a
Neo4j Relate graph (`data/family.rl`, opened read-only in process). Each durable question runs as a
workflow on **Diagrid**, and the agent deploys on **Nasiko** (A2A). Locally, `uv run serve` also
hosts a Web UI at `/` with Offline / Local LLM / Durable mode badges.

## Rules

- **Never show or ask for secret values.** Don't ask the user to paste a token or API key into the
  chat, and don't `cat`, `echo` or print `.env`, `DAPR_API_TOKEN` or API keys. Use the helper
  commands below (they print names only), or let the user type the value into `.env` or a console.
- **Interactive sign-ins are the user's to run.** `nasiko auth login` and `diagrid login` open a
  browser. Ask the user to run them. Wait for them to confirm.
- **Ask before anything that creates or changes cloud resources:** creating a Diagrid agent,
  uploading, starting/stopping, setting secrets, creating LLM configs.
- **Never `nasiko upload .` (a directory).** It zips everything, including `.env`. Upload a zip made
  with `git archive` (tracked files only), or have the user deploy their GitHub fork from the console.
- **Never pass `--writable`** on the free plan.
- **One Diagrid agent (app id) per running copy.** Use `kid-scheduler` for Nasiko and
  `kid-scheduler-dev` for local runs.
- **Nasiko CLI quirk: name vs id.** `nasiko secrets` wants the **name**; `stop`/`start` often want
  the **id** (`nasiko ps` lists both).

## Install the CLIs (once)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://registry.nasiko.com/r/nasiko/install | bash
curl -o- https://downloads.diagrid.io/cli/install.sh | bash
uv sync
```

## Path A: try it locally

1. No keys needed:
   ```bash
   uv run graph-build
   uv run tools-demo
   uv run serve          # open http://localhost:8000 — Offline Graph Explorer Mode
   ```
2. Ask the user to run `diagrid login`. Then, with their OK:
   ```bash
   diagrid agent create kid-scheduler-dev --project default --wait
   uv run diagrid-env kid-scheduler-dev
   ```
3. User adds an LLM key to `.env` themselves (`OPENAI_API_KEY=…`). Check without showing:
   `grep -c '^OPENAI_API_KEY=.' .env`
4. `uv run ask "Elena is stuck in traffic — who can pick up Maya?"` or use the Web UI / A2A.

## Path B: deploy to Nasiko (free plan)

Confirm each step with the user.

1. User runs `nasiko auth login` and `diagrid login`. Active cluster should be
   `https://free.app.nasiko.com`.
2. `diagrid agent create kid-scheduler --project default --wait`
3. Commit changes, bump `AgentCard.json` `"version"`, then:
   ```bash
   git archive --format=zip -o kid-scheduler.zip HEAD
   nasiko upload -n kid-scheduler kid-scheduler.zip
   nasiko ps
   ```
4. Secrets (names printed, values not):
   ```bash
   uv run nasiko-secrets kid-scheduler kid-scheduler --crash-demo
   ```
5. LLM config: user provides the key; attach a config (default model `gpt-6.1-terra`).
6. `nasiko stop <AGENT_ID> && nasiko start <AGENT_ID>` then
   `nasiko logs kid-scheduler -n 200` (want "durable runtime started").
7. Test:
   `nasiko chat -a kid-scheduler --new "If Oakfield rainouts, what is affected?"`

**Crash demo** (needs `--crash-demo`): ask with `#crash` in Try it / chat. Look for `RECOVERY:` in logs.

## Changing the agent

- **Tools** in `kid_scheduler/tools.py`: Cypher in a CrewAI `@tool`. Python defaults on optional
  args; return JSON strings; no `from __future__ import annotations`.
- **Instructions** in `kid_scheduler/agent.py`. **Data** in `data/seed` + `data/docs`; rebuild with
  `uv run graph-build`.
- **Web UI** in `kid_scheduler/static/` + routes in `kid_scheduler/server.py` / `demo_api.py`.
  Do not write to disk at runtime (Nasiko read-only FS). Only writable place is `/dev/shm`.
- **Check:** `uv run pytest -q`, then `uv run bench` (needs `.env`).
