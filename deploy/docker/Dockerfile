# Groot for the always-on box (docs/always-on.md). Build from the repo root:
#   docker compose -f deploy/docker/compose.yaml up -d --build
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
COPY config ./config
RUN uv sync --locked --no-dev

RUN useradd --create-home --uid 1000 groot && mkdir /data && chown groot /data
USER groot

ENV PATH="/app/.venv/bin:$PATH" GROOT_DATA_DIR=/data
CMD ["groot", "serve"]
