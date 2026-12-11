"""Diagrid durable parent-approval workflow with graceful local fallback."""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from bay_area_kids_events.a2a_client import KidSchedulerClient
from bay_area_kids_events.approvals_store import ApprovalsStore
from bay_area_kids_events.events import get_event

WORKFLOW_NAME = "event_approval_workflow"
STATUS_WAITING = "WAITING_FOR_PARENT_APPROVAL"
STATUS_APPROVED = "APPROVED"
STATUS_DECLINED = "DECLINED"
STATUS_RUNNING = "RUNNING"
STATUS_FAILED = "FAILED"
STATUS_TIMED_OUT = "TIMED_OUT"

PARENT_APPROVAL_EVENT = "parent_approval"
DEFAULT_APPROVAL_TIMEOUT_HOURS = 24


def diagrid_configured() -> bool:
    """True when Diagrid Catalyst env vars are present (no local sidecar required)."""
    return bool(
        os.environ.get("DAPR_GRPC_ENDPOINT")
        or os.environ.get("DAPR_HTTP_ENDPOINT")
        or os.environ.get("DAPR_API_TOKEN")
    )


def runtime_mode() -> str:
    return "durable" if diagrid_configured() else "local"


# ---------------------------------------------------------------------------
# Activities (pure-ish callables; used by both Dapr and local runtimes)
# ---------------------------------------------------------------------------


def select_event_activity(payload: dict[str, Any]) -> dict[str, Any]:
    event_id = (payload or {}).get("event_id")
    if not event_id:
        raise ValueError("event_id is required")
    event = get_event(str(event_id))
    if event is None:
        raise ValueError(f"Unknown event_id: {event_id}")
    return {"event": event, "selected_at": datetime.now(timezone.utc).isoformat()}


def check_with_kid_scheduler_activity(payload: dict[str, Any]) -> dict[str, Any]:
    event = (payload or {}).get("event")
    if not event:
        selected = select_event_activity(payload)
        event = selected["event"]
    client = KidSchedulerClient()
    result = client.check_event(event)
    return {
        "scheduler": result,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }


def finalize_decision_activity(payload: dict[str, Any]) -> dict[str, Any]:
    event = (payload or {}).get("event") or {}
    approval = (payload or {}).get("approval") or {}
    approved = bool(approval.get("approved"))
    parent = str(approval.get("parent") or approval.get("by") or "Parent")
    note = str(approval.get("note") or "")
    decided_at = str(approval.get("decided_at") or datetime.now(timezone.utc).isoformat())
    follow_up: dict[str, Any] | None = None
    if approved and event:
        client = (payload or {}).get("scheduler_client")
        if client is None:
            client = KidSchedulerClient()
        follow_up = client.confirm_approval(event, parent=parent, note=note)
    return {
        "approved": approved,
        "parent": parent,
        "note": note,
        "decided_at": decided_at,
        "follow_up": follow_up,
        "status": STATUS_APPROVED if approved else STATUS_DECLINED,
    }


def _when_any(ctx, tasks):
    """Newer Dapr contexts have no ctx.when_any; use the module-level helper."""
    fn = getattr(ctx, "when_any", None)
    if callable(fn):
        return fn(tasks)
    import dapr.ext.workflow as wf

    return wf.when_any(tasks)


def event_approval_workflow(ctx, payload: dict[str, Any]):
    """Durable workflow: select → Kid Scheduler A2A check → wait for parent → finalize.

    Uses ``ctx.wait_for_external_event("parent_approval")`` raced with a durable
    timer so the run can survive process restarts while Mom/Dad decide.
    """
    data = dict(payload or {})
    selected = yield ctx.call_activity(select_event_activity, input=data)
    data = {**data, **selected}
    checked = yield ctx.call_activity(check_with_kid_scheduler_activity, input=data)
    data = {**data, **checked}

    if not getattr(ctx, "is_replaying", False):
        ctx.set_custom_status(STATUS_WAITING)

    timeout_hours = int(data.get("timeout_hours") or DEFAULT_APPROVAL_TIMEOUT_HOURS)
    approval_task = ctx.wait_for_external_event(PARENT_APPROVAL_EVENT)
    timeout_task = ctx.create_timer(timedelta(hours=timeout_hours))
    winner = yield _when_any(ctx, [approval_task, timeout_task])

    if winner == timeout_task:
        approval = {
            "approved": False,
            "parent": "system",
            "note": f"Timed out after {timeout_hours}h waiting for parent approval",
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "timed_out": True,
        }
    else:
        raw = approval_task.get_result() if hasattr(approval_task, "get_result") else None
        if raw is None and hasattr(ctx, "get_event_result"):
            raw = None
        # Dapr yields the event payload directly from when_any in some SDK versions;
        # normalize common shapes.
        if isinstance(winner, dict):
            raw = winner
        elif hasattr(winner, "get_result"):
            try:
                raw = winner.get_result()
            except Exception:  # noqa: BLE001
                raw = raw
        approval = raw if isinstance(raw, dict) else {"approved": False, "parent": "unknown", "note": str(raw)}

    finalized = yield ctx.call_activity(
        finalize_decision_activity,
        input={**data, "approval": approval},
    )
    return {**data, "approval": approval, "final": finalized}


def _with_ctx(activity):
    """Dapr calls activities as fn(ctx, input); ours take just the payload dict."""
    # NB: no functools.wraps — Dapr inspects the signature, and __wrapped__ would make it
    # see the original single-argument function and call it without the input.
    def wrapper(ctx, payload=None):
        return activity(payload)

    wrapper.__name__ = activity.__name__
    wrapper.__qualname__ = activity.__qualname__
    return wrapper


def register_dapr_workflows(runtime=None):
    """Register workflow + activities on a Dapr WorkflowRuntime."""
    if runtime is None:
        from dapr.ext.workflow import WorkflowRuntime

        runtime = WorkflowRuntime()
    runtime.register_workflow(event_approval_workflow)
    for activity in (
        select_event_activity,
        check_with_kid_scheduler_activity,
        finalize_decision_activity,
    ):
        runtime.register_activity(_with_ctx(activity))
    return runtime


# ---------------------------------------------------------------------------
# Orchestrator used by the FastAPI app (local + durable)
# ---------------------------------------------------------------------------


class ApprovalOrchestrator:
    """Starts approval runs and raises parent_approval events.

    Durable Mode: Dapr WorkflowClient against Diagrid Catalyst endpoints.
    Local Mode: in-process state machine persisted via ApprovalsStore.
    """

    def __init__(
        self,
        store: ApprovalsStore | None = None,
        *,
        scheduler_client: KidSchedulerClient | None = None,
    ):
        self.store = store or ApprovalsStore()
        self.scheduler_client = scheduler_client or KidSchedulerClient()
        self._local_events: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._workflow_runtime = None
        self._workflow_client = None
        self._worker_started = False
        if diagrid_configured():
            self._try_start_dapr()

    @property
    def mode(self) -> str:
        return runtime_mode()

    def _try_start_dapr(self) -> None:
        try:
            from dapr.ext.workflow import DaprWorkflowClient, WorkflowRuntime

            self._workflow_runtime = register_dapr_workflows(WorkflowRuntime())
            # Start worker in background — Diagrid pulls work over gRPC.
            thread = threading.Thread(
                target=self._workflow_runtime.start,
                name="dapr-workflow-runtime",
                daemon=True,
            )
            thread.start()
            self._workflow_client = DaprWorkflowClient()
            self._worker_started = True
        except Exception as exc:  # noqa: BLE001 — fall back to local
            self._workflow_runtime = None
            self._workflow_client = None
            self._worker_started = False
            self._dapr_error = str(exc)

    def propose(self, event_id: str, *, requested_by: str = "ui") -> dict[str, Any]:
        event = get_event(event_id)
        if event is None:
            raise ValueError(f"Unknown event_id: {event_id}")

        workflow_id = f"evt-{event_id}-{uuid.uuid4().hex[:10]}"
        # Activity 1
        selected = select_event_activity({"event_id": event_id})
        # Activity 2 — always run immediately so the UI can show the A2A report
        # while waiting for parent approval (local and durable paths).
        checked = self._run_scheduler_check(event)

        record = {
            "workflow_id": workflow_id,
            "event_id": event_id,
            "event": event,
            "status": STATUS_WAITING,
            "mode": self.mode,
            "requested_by": requested_by,
            "scheduler": checked,
            "decision": None,
            "final": None,
        }
        self.store.upsert(record)

        if self.mode == "durable" and self._workflow_client is not None:
            try:
                instance_id = self._workflow_client.schedule_new_workflow(
                    workflow=event_approval_workflow,
                    input={
                        "event_id": event_id,
                        "workflow_id": workflow_id,
                        "timeout_hours": DEFAULT_APPROVAL_TIMEOUT_HOURS,
                    },
                    instance_id=workflow_id,
                )
                self.store.update_status(
                    workflow_id,
                    status=STATUS_WAITING,
                    extra={"dapr_instance_id": instance_id, "mode": "durable"},
                )
            except Exception as exc:  # noqa: BLE001
                # Keep local waiting state; surface the Dapr error on the record.
                self.store.update_status(
                    workflow_id,
                    status=STATUS_WAITING,
                    extra={"mode": "local", "dapr_error": str(exc)},
                )
        else:
            with self._lock:
                self._local_events[workflow_id] = {"waiting": True}

        return self.store.get(workflow_id) or record

    def _run_scheduler_check(self, event: dict[str, Any]) -> dict[str, Any]:
        # Prefer injected client so tests can stub without patching activities.
        try:
            return self.scheduler_client.check_event(event)
        except Exception as exc:  # noqa: BLE001
            return {
                "ok": False,
                "target_url": getattr(self.scheduler_client, "base_url", ""),
                "transport": "offline",
                "answer": f"Scheduler check failed: {exc}",
                "crew_steps": [],
                "latency_ms": 0,
                "error": str(exc),
            }

    def raise_parent_approval(
        self,
        workflow_id: str,
        *,
        approved: bool,
        parent: str,
        note: str = "",
    ) -> dict[str, Any]:
        current = self.store.get(workflow_id)
        if current is None:
            raise KeyError(f"Unknown workflow_id: {workflow_id}")
        if current.get("status") not in {STATUS_WAITING, STATUS_RUNNING}:
            return current

        decision = {
            "approved": bool(approved),
            "parent": parent,
            "note": note,
            "decided_at": datetime.now(timezone.utc).isoformat(),
        }

        if (
            current.get("mode") == "durable"
            and self._workflow_client is not None
            and diagrid_configured()
        ):
            try:
                self._workflow_client.raise_workflow_event(
                    instance_id=workflow_id,
                    event_name=PARENT_APPROVAL_EVENT,
                    data=decision,
                )
            except Exception as exc:  # noqa: BLE001
                decision["dapr_raise_error"] = str(exc)
                return self._finalize_local(workflow_id, decision)

            # Optimistic local finalize for UI while Dapr continues.
            return self._finalize_local(workflow_id, decision, mark_dapr=True)

        return self._finalize_local(workflow_id, decision)

    def _finalize_local(
        self,
        workflow_id: str,
        decision: dict[str, Any],
        *,
        mark_dapr: bool = False,
    ) -> dict[str, Any]:
        current = self.store.get(workflow_id) or {"workflow_id": workflow_id}
        event = current.get("event") or get_event(current.get("event_id", ""))
        final = finalize_decision_activity(
            {
                "event": event,
                "approval": decision,
                "scheduler": current.get("scheduler"),
                "scheduler_client": self.scheduler_client,
            }
        )
        status = final["status"]
        extra: dict[str, Any] = {"final": final}
        if mark_dapr:
            extra["dapr_event_raised"] = True
        with self._lock:
            self._local_events.pop(workflow_id, None)
        return self.store.update_status(
            workflow_id,
            status=status,
            decision=decision,
            extra=extra,
        )

    def list_approvals(self) -> list[dict[str, Any]]:
        return self.store.list()

    def get_approval(self, workflow_id: str) -> dict[str, Any] | None:
        return self.store.get(workflow_id)


_orchestrator: ApprovalOrchestrator | None = None
_orchestrator_lock = threading.Lock()


def get_orchestrator() -> ApprovalOrchestrator:
    global _orchestrator
    with _orchestrator_lock:
        if _orchestrator is None:
            _orchestrator = ApprovalOrchestrator()
        return _orchestrator


def reset_orchestrator(store: ApprovalsStore | None = None, **kwargs: Any) -> ApprovalOrchestrator:
    """Test helper to replace the process-wide orchestrator."""
    global _orchestrator
    with _orchestrator_lock:
        _orchestrator = ApprovalOrchestrator(store=store, **kwargs)
        return _orchestrator


def raise_parent_approval(
    workflow_id: str,
    approved: bool,
    parent: str,
    note: str = "",
) -> dict[str, Any]:
    """Public helper used by HTTP handlers and tests."""
    return get_orchestrator().raise_parent_approval(
        workflow_id,
        approved=approved,
        parent=parent,
        note=note,
    )
