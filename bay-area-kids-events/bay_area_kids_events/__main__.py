"""CLI entry: ``uv run serve`` / container ``serve`` → uvicorn on PORT (default 8002 locally)."""

from __future__ import annotations

import os

from dotenv import load_dotenv


def main() -> None:
    load_dotenv(override=False)
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    # Local default 8002; Nasiko Dockerfile sets PORT=8000.
    port = int(os.environ.get("PORT", "8002"))
    uvicorn.run(
        "bay_area_kids_events.app:app",
        host=host,
        port=port,
        reload=os.environ.get("RELOAD", "").lower() in {"1", "true", "yes"},
    )


if __name__ == "__main__":
    main()
