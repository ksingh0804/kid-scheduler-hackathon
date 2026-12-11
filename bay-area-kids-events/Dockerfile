FROM python:3.12-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app

# Nasiko Free: arbitrary non-root UID + READ-ONLY root FS. Install everything at build time.
# UV_NO_CACHE keeps uv's download cache out of the image (large CrewAI dependency tree).
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY AgentCard.json ./
COPY bay_area_kids_events ./bay_area_kids_events
# CrewAI creates dirs under HOME at import time; with a read-only FS mkdir(exist_ok=True) only
# succeeds if they already exist, so import it once at build time with the runtime HOME.
ENV HOME=/app/.home CREWAI_STORAGE_DIR=bay-area-kids-events
RUN uv sync --frozen --no-dev \
 && mkdir -p /app/.home/tmp /app/data \
 && OPENAI_API_KEY=build .venv/bin/python -c "import crewai; from crewai import Agent, Crew, Task, LLM; from crewai.tools import tool; import bay_area_kids_events.app" \
 && chmod -R a+rX /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    CREWAI_DISABLE_TELEMETRY=true CREWAI_TRACING_ENABLED=false OTEL_SDK_DISABLED=true \
    LITELLM_LOCAL_MODEL_COST_MAP=True TMPDIR=/dev/shm XDG_DATA_HOME=/dev/shm/xdg \
    PORT=8000

USER 65534
EXPOSE 8000

CMD ["serve"]
