"""Web UI + demo API endpoints — no Diagrid required."""

from starlette.testclient import TestClient

from kid_scheduler.demo_api import DEMO_SCENARIOS, detect_mode, run_scenario_offline
from kid_scheduler.server import build_app


def test_detect_mode_offline_without_keys(monkeypatch):
    for key in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "OLLAMA_ENDPOINT",
        "DAPR_APP_ID",
        "DAPR_GRPC_ENDPOINT",
        "DAPR_HTTP_ENDPOINT",
        "DAPR_API_TOKEN",
    ):
        monkeypatch.delenv(key, raising=False)
    mode = detect_mode()
    assert mode["mode"] == "offline"
    assert "Offline" in mode["label"]


def test_offline_scenario_traffic():
    out = run_scenario_offline("traffic-backup")
    assert "answer" in out
    assert out.get("crew_steps") and len(out["crew_steps"]) == 3
    assert "Mom" in out["scenario"]["prompt"]
    assert "Crew Discussion" in out["answer"] or out.get("crew_decision")


def test_ui_and_api_endpoints(monkeypatch):
    for key in ("DAPR_APP_ID", "DAPR_GRPC_ENDPOINT", "DAPR_HTTP_ENDPOINT", "DAPR_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_ENDPOINT"):
        monkeypatch.delenv(key, raising=False)

    with TestClient(build_app()) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert b"Kid Scheduler" in home.content

        css = client.get("/static/styles.css")
        assert css.status_code == 200
        assert b"--accent" in css.content

        health = client.get("/healthz").json()
        assert health["ok"] is True
        assert health["mode"] == "offline"

        mode = client.get("/api/mode").json()
        assert mode["mode"] == "offline"

        scenarios = client.get("/api/scenarios").json()["scenarios"]
        assert len(scenarios) == len(DEMO_SCENARIOS)

        crew = client.get("/api/crew").json()
        assert len(crew["roster"]) == 3
        assert crew["process"] == "sequential"

        stats = client.get("/api/graph/stats").json()
        assert stats["nodes"] > 10

        schedule = client.get("/api/schedule").json()
        assert schedule["count"] >= 6

        demo = client.post("/api/demo/rainout").json()
        assert "answer" in demo
        assert demo.get("crew_steps") and len(demo["crew_steps"]) == 3

        chat = client.post("/api/chat", json={"prompt": "What's Maya's schedule?"}).json()
        assert "answer" in chat
        assert chat.get("crew_steps")

        tool = client.post(
            "/api/tools/get_child_schedule",
            json={"child": "Leo"},
        ).json()
        assert "result" in tool
        assert tool["result"]["count"] >= 1
