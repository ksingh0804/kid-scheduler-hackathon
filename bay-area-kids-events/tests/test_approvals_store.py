from __future__ import annotations

import os
from pathlib import Path

from bay_area_kids_events.approvals_store import (
    READONLY_FALLBACK_PATH,
    ApprovalsStore,
    resolve_approvals_path,
)


def test_resolve_uses_approvals_path_env(tmp_path, monkeypatch):
    target = tmp_path / "custom.json"
    monkeypatch.setenv("APPROVALS_PATH", str(target))
    assert resolve_approvals_path() == target


def test_resolve_falls_back_when_preferred_not_writable(tmp_path, monkeypatch):
    monkeypatch.delenv("APPROVALS_PATH", raising=False)
    ro = tmp_path / "ro"
    ro.mkdir()
    preferred = ro / "approvals.json"
    # Make parent read-only so mkdir/write fails.
    ro.chmod(0o555)

    try:
        resolved = resolve_approvals_path(preferred)
        assert resolved == READONLY_FALLBACK_PATH or resolved != preferred
        # Even if /dev/shm is used, store should be usable.
        store = ApprovalsStore(path=preferred)
        saved = store.upsert(
            {
                "workflow_id": "wf-ro-1",
                "status": "WAITING_FOR_PARENT_APPROVAL",
                "event_id": "x",
            }
        )
        assert saved["workflow_id"] == "wf-ro-1"
        assert store.get("wf-ro-1") is not None
        assert store.path.exists()
    finally:
        ro.chmod(0o755)


def test_store_roundtrip(tmp_path):
    path = tmp_path / "ok" / "approvals.json"
    store = ApprovalsStore(path=path)
    store.upsert({"workflow_id": "a", "status": "WAITING_FOR_PARENT_APPROVAL"})
    store.update_status("a", status="APPROVED", decision={"approved": True, "parent": "Priya"})
    assert store.get("a")["status"] == "APPROVED"
    assert path.exists()
