# Stage 1: Build Next.js static export (zero Node server at runtime)
FROM node:24-slim AS web-builder
WORKDIR /build/web
ENV NEXT_TELEMETRY_DISABLED=1
RUN corepack enable && corepack prepare pnpm@10.15.0 --activate
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm typecheck && pnpm build

# Stage 2: Production Python 3.12 runtime image (API + Worker entry points)
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    SCOUT_STATIC_DIR=/app/web/out \
    SCOUT_SAMPLES_DIR=/app/samples \
    LANGCHAIN_TRACING_V2=false

RUN apt-get update && apt-get install -y --no-install-recommends \
      curl \
      ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.6.6 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock alembic.ini README.md ./
COPY backend/ ./backend/
COPY samples/ ./samples/
RUN uv sync --frozen --no-dev --python 3.12

COPY --from=web-builder /build/web/out ./web/out
COPY scripts/render-start.sh ./scripts/render-start.sh

# Run as non-root workstation service user
RUN useradd --create-home --shell /bin/bash scout && chown -R scout:scout /app
USER scout

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

CMD ["uv", "run", "--no-sync", "scout", "api", "--host", "0.0.0.0", "--port", "8000"]
