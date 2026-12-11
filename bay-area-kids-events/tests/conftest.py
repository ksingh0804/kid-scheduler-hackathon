from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Force local mode for tests — never talk to a real Diagrid project.
for key in (
    "DAPR_APP_ID",
    "DAPR_GRPC_ENDPOINT",
    "DAPR_HTTP_ENDPOINT",
    "DAPR_API_TOKEN",
    "DAPR_GRPC_PORT",
    "DAPR_HTTP_PORT",
):
    os.environ.pop(key, None)

os.environ.setdefault("KID_SCHEDULER_URL", "http://localhost:8001")
os.environ.setdefault("NASIKO_OTLP_DISABLE", "1")


@pytest.fixture()
def approvals_path(tmp_path: Path) -> Path:
    return tmp_path / "approvals.json"


@pytest.fixture()
def orchestrator(approvals_path: Path, monkeypatch: pytest.MonkeyPatch):
    from bay_area_kids_events.approvals_store import ApprovalsStore
    from bay_area_kids_events.a2a_client import KidSchedulerClient
    from bay_area_kids_events import workflow as wf

    class FakeClient(KidSchedulerClient):
        def __init__(self):
            super().__init__(base_url="http://kid-scheduler.test")

        def check_event(self, event):
            return {
                "ok": True,
                "target_url": self.base_url,
                "transport": "a2a_jsonrpc",
                "answer": (
                    f"No hard conflicts for {event['title']}. "
                    "Priya can drive; Leo has a quiet afternoon."
                ),
                "crew_steps": [{"agent": "scheduler", "detail": "checked"}],
                "latency_ms": 12,
                "error": None,
            }

        def confirm_approval(self, event, *, parent, note=""):
            return {
                "ok": True,
                "target_url": self.base_url,
                "transport": "a2a_jsonrpc",
                "answer": f"Noted approval by {parent} for {event['title']}.",
                "crew_steps": [],
                "latency_ms": 8,
                "error": None,
            }

        def ping(self):
            return {
                "ok": True,
                "status_code": 200,
                "target_url": self.base_url,
                "latency_ms": 3,
                "error": None,
            }

    store = ApprovalsStore(approvals_path)
    orch = wf.reset_orchestrator(store=store, scheduler_client=FakeClient())
    yield orch
    monkeypatch.setattr(wf, "_orchestrator", None)


@pytest.fixture()
def client(orchestrator):
    from bay_area_kids_events.app import app

    with TestClient(app) as test_client:
        yield test_client
