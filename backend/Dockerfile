FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /usr/local/bin/uv

# WeasyPrint renders PDFs with Pango; HarfBuzz-subset keeps embedded fonts small; potrace traces colouring pages to vectors.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 potrace \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Two malloc arenas, not eight per CPU: the threads that cut pictures and lay out PDFs each kept their own heap.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 MALLOC_ARENA_MAX=2

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app

ENV PATH="/app/.venv/bin:$PATH"

# Render sets $PORT. The worker service overrides this command with `python -m app.worker`.
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port ${PORT:-8000}"]
