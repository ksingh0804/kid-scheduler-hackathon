"""Lightweight persistent JSON store for parent-approval workflow state."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "approvals.json"
READONLY_FALLBACK_PATH = Path("/dev/shm/bay-area-kids-events-approvals.json")

_lock = threading.RLock()
logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _path_is_writable(path: Path) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        probe = path.parent / f".write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        if path.exists():
            # Ensure we can open for append/update.
            with path.open("a", encoding="utf-8"):
                pass
        return True
    except OSError:
        return False


def resolve_approvals_path(preferred: str | Path | None = None) -> Path:
    """Pick a writable approvals path for local disks and Nasiko read-only roots."""
    env_path = (os.environ.get("APPROVALS_PATH") or "").strip()
    if env_path:
        return Path(env_path)

    candidate = Path(preferred) if preferred else DEFAULT_PATH
    if _path_is_writable(candidate):
        return candidate

    fallback = READONLY_FALLBACK_PATH
    logger.warning(
        "Approvals path %s is not writable; falling back to %s",
        candidate,
        fallback,
    )
    fallback.parent.mkdir(parents=True, exist_ok=True)
    return fallback


class ApprovalsStore:
    def __init__(self, path: str | Path | None = None):
        if path is not None:
            # Explicit path (tests): still tolerate read-only by falling back.
            explicit = Path(path)
            self.path = explicit if _path_is_writable(explicit) else resolve_approvals_path(explicit)
        else:
            self.path = resolve_approvals_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"approvals": []})

    def _read(self) -> dict[str, Any]:
        with self.path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"approvals": []}
        data.setdefault("approvals", [])
        return data

    def _write(self, data: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
                fh.write("\n")
            tmp.replace(self.path)
        except OSError:
            # Last-resort: switch to /dev/shm mid-flight (Nasiko RO root).
            if self.path != READONLY_FALLBACK_PATH:
                self.path = READONLY_FALLBACK_PATH
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                with tmp.open("w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, sort_keys=True)
                    fh.write("\n")
                tmp.replace(self.path)
            else:
                raise

    def list(self) -> list[dict[str, Any]]:
        with _lock:
            items = list(self._read().get("approvals") or [])
        return sorted(items, key=lambda a: a.get("updated_at") or a.get("created_at") or "", reverse=True)

    def get(self, workflow_id: str) -> dict[str, Any] | None:
        with _lock:
            for item in self._read().get("approvals") or []:
                if item.get("workflow_id") == workflow_id:
                    return dict(item)
        return None

    def upsert(self, record: dict[str, Any]) -> dict[str, Any]:
        workflow_id = record["workflow_id"]
        with _lock:
            data = self._read()
            approvals = list(data.get("approvals") or [])
            now = _now()
            found = False
            for idx, item in enumerate(approvals):
                if item.get("workflow_id") == workflow_id:
                    merged = {**item, **record, "updated_at": now}
                    if "created_at" not in merged:
                        merged["created_at"] = now
                    approvals[idx] = merged
                    found = True
                    saved = merged
                    break
            if not found:
                saved = {
                    **record,
                    "created_at": record.get("created_at") or now,
                    "updated_at": now,
                }
                approvals.insert(0, saved)
            data["approvals"] = approvals
            self._write(data)
            return dict(saved)

    def update_status(
        self,
        workflow_id: str,
        *,
        status: str,
        decision: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = self.get(workflow_id) or {"workflow_id": workflow_id}
        current["status"] = status
        if decision is not None:
            current["decision"] = decision
        if extra:
            current.update(extra)
        return self.upsert(current)
