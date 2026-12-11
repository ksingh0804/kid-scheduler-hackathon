"""Kid Scheduler: CrewAI + Diagrid (durable) + Relate GraphRAG, served over A2A + Web UI."""

import os

try:  # load .env before any module reads the environment; real env vars win
    from dotenv import load_dotenv

    load_dotenv(override=False)
except ImportError:
    pass


def _writable(path: str | None) -> bool:
    try:
        return bool(path) and os.path.isdir(path) and os.access(path, os.W_OK)
    except OSError:
        return False


def _readonly_fs_guard() -> None:
    """CrewAI creates per-user directories under HOME as soon as it is imported.
    Nasiko Free has a read-only root filesystem — move HOME if needed."""
    if _writable(os.path.expanduser("~")) and _writable(os.environ.get("TMPDIR") or "/tmp"):
        return
    for d in (os.environ.get("TMPDIR"), "/tmp", "/dev/shm", "/workspace"):
        if _writable(d):
            os.environ["TMPDIR"] = d
            os.environ["HOME"] = os.path.join(d, "home")
            os.makedirs(os.environ["HOME"], exist_ok=True)
            return
    import tempfile

    home = os.environ.get("KID_SCHEDULER_RO_HOME", "/app/.home")
    os.environ["HOME"] = home
    os.environ["TMPDIR"] = tempfile.tempdir = os.path.join(home, "tmp")


os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
_readonly_fs_guard()
