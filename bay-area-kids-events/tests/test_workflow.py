from bay_area_kids_events.workflow import (
    STATUS_APPROVED,
    STATUS_DECLINED,
    STATUS_WAITING,
    WORKFLOW_NAME,
    diagrid_configured,
    event_approval_workflow,
    finalize_decision_activity,
    raise_parent_approval,
    runtime_mode,
    select_event_activity,
)


def test_runtime_defaults_to_local(monkeypatch):
    monkeypatch.delenv("DAPR_GRPC_ENDPOINT", raising=False)
    monkeypatch.delenv("DAPR_HTTP_ENDPOINT", raising=False)
    monkeypatch.delenv("DAPR_API_TOKEN", raising=False)
    assert diagrid_configured() is False
    assert runtime_mode() == "local"


def test_diagrid_configured_when_endpoint_set(monkeypatch):
    monkeypatch.setenv("DAPR_GRPC_ENDPOINT", "https://grpc.example.diagrid.cloud")
    assert diagrid_configured() is True
    assert runtime_mode() == "durable"


def test_select_event_activity():
    selected = select_event_activity({"event_id": "childrens-fairyland-oakland"})
    assert selected["event"]["city"] == "Oakland"


def test_select_event_activity_rejects_unknown():
    try:
        select_event_activity({"event_id": "nope"})
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "Unknown" in str(exc)


def test_propose_waiting_then_approve(orchestrator):
    record = orchestrator.propose("brentwood-farmers-kids-zone")
    assert record["status"] == STATUS_WAITING
    assert record["workflow_id"].startswith("evt-")
    assert "Priya can drive" in record["scheduler"]["answer"]

    decided = raise_parent_approval(
        record["workflow_id"],
        approved=True,
        parent="Priya",
        note="Pack snacks",
    )
    assert decided["status"] == STATUS_APPROVED
    assert decided["decision"]["parent"] == "Priya"
    assert decided["final"]["follow_up"]["ok"] is True


def test_propose_then_decline(orchestrator):
    record = orchestrator.propose("lindsay-wildlife-walnut-creek")
    decided = orchestrator.raise_parent_approval(
        record["workflow_id"],
        approved=False,
        parent="Jordan",
        note="Soccer conflict",
    )
    assert decided["status"] == STATUS_DECLINED
    assert decided["decision"]["note"] == "Soccer conflict"


def test_finalize_decision_activity_decline_skips_follow_up(monkeypatch):
    called = {"confirm": False}

    class Boom:
        def confirm_approval(self, *args, **kwargs):
            called["confirm"] = True
            raise AssertionError("should not confirm on decline")

    monkeypatch.setattr(
        "bay_area_kids_events.workflow.KidSchedulerClient",
        lambda: Boom(),
    )
    result = finalize_decision_activity(
        {
            "event": {"title": "x", "id": "x"},
            "approval": {"approved": False, "parent": "Priya", "note": ""},
        }
    )
    assert result["status"] == STATUS_DECLINED
    assert result["follow_up"] is None
    assert called["confirm"] is False


def test_workflow_name_and_generator_steps(monkeypatch):
    assert WORKFLOW_NAME == "event_approval_workflow"

    class FakeTask:
        def __init__(self, name):
            self.name = name
            self._result = None

        def get_result(self):
            return self._result

    class FakeCtx:
        is_replaying = False

        def __init__(self):
            self.custom_status = None
            self.calls = []

        def call_activity(self, fn, input=None):
            self.calls.append(fn.__name__)
            return ("activity", fn, input)

        def set_custom_status(self, status):
            self.custom_status = status

        def wait_for_external_event(self, name):
            task = FakeTask(name)
            task._result = {
                "approved": True,
                "parent": "Priya",
                "note": "go",
                "decided_at": "2026-01-01T00:00:00+00:00",
            }
            return task

        def create_timer(self, delta):
            return FakeTask("timer")

        def when_any(self, tasks):
            # Parent approval wins — Dapr yields the winning task object.
            return tasks[0]

    monkeypatch.setattr(
        "bay_area_kids_events.workflow.KidSchedulerClient",
        lambda: type(
            "C",
            (),
            {
                "confirm_approval": staticmethod(
                    lambda event, parent="", note="": {"ok": True, "answer": "noted"}
                )
            },
        )(),
    )

    ctx = FakeCtx()
    gen = event_approval_workflow(ctx, {"event_id": "brentwood-farmers-kids-zone"})

    step = next(gen)
    assert step[0] == "activity"
    assert step[1].__name__ == "select_event_activity"
    selected = select_event_activity(step[2])

    step = gen.send(selected)
    assert step[1].__name__ == "check_with_kid_scheduler_activity"
    checked = {
        "scheduler": {"ok": True, "answer": "ok"},
        "event": selected["event"],
        "checked_at": "t",
    }

    step = gen.send(checked)
    assert ctx.custom_status == STATUS_WAITING
    # Yield from when_any — send the winning approval task back in.
    assert isinstance(step, FakeTask)
    assert step.name == "parent_approval"

    step = gen.send(step)
    assert step[0] == "activity"
    assert step[1].__name__ == "finalize_decision_activity"
    final = {
        "approved": True,
        "parent": "Priya",
        "note": "go",
        "decided_at": "2026-01-01T00:00:00+00:00",
        "follow_up": {"ok": True},
        "status": STATUS_APPROVED,
    }
    try:
        gen.send(final)
        raise AssertionError("workflow generator should have returned")
    except StopIteration as done:
        result = done.value
    assert result["approval"]["approved"] is True
    assert result["final"]["status"] == STATUS_APPROVED


def test_store_persists_across_orchestrator_reload(approvals_path, orchestrator):
    record = orchestrator.propose("habitot-mobile-east-bay")
    wid = record["workflow_id"]

    from bay_area_kids_events.approvals_store import ApprovalsStore
    from bay_area_kids_events.workflow import ApprovalOrchestrator

    reloaded = ApprovalOrchestrator(store=ApprovalsStore(approvals_path), scheduler_client=orchestrator.scheduler_client)
    found = reloaded.get_approval(wid)
    assert found is not None
    assert found["status"] == STATUS_WAITING


def test_register_dapr_workflows_activities_accept_ctx():
    registered = {}

    class FakeRuntime:
        def register_workflow(self, fn):
            pass

        def register_activity(self, fn):
            registered[fn.__name__] = fn

    from bay_area_kids_events.workflow import register_dapr_workflows

    register_dapr_workflows(FakeRuntime())
    out = registered["select_event_activity"](object(), {"event_id": "childrens-fairyland-oakland"})
    assert out["event"]["id"] == "childrens-fairyland-oakland"


def test_registered_activity_signature_gets_input_from_dapr():
    import inspect

    from dapr.ext.workflow.workflow_runtime import _make_activity_wrapper
    import logging

    registered = {}

    class FakeRuntime:
        def register_workflow(self, fn):
            pass

        def register_activity(self, fn):
            registered[fn.__name__] = fn

    from bay_area_kids_events.workflow import register_dapr_workflows

    register_dapr_workflows(FakeRuntime())
    wrapped = _make_activity_wrapper(registered["select_event_activity"], logging.getLogger("t"))
    out = wrapped(object(), {"event_id": "childrens-fairyland-oakland"})
    assert out["event"]["id"] == "childrens-fairyland-oakland"
