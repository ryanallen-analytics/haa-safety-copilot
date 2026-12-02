FROM python:3.13-slim

# uv, copied from its official image (pinned to the local uv version)
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# 1. Dependencies only: this layer is cached until uv.lock changes
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# 2. The project itself
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:$PATH"

# Unprivileged user that can write only its own logs directory
RUN useradd --create-home appuser \
    && mkdir -p /app/logs \
    && chown appuser /app/logs
USER appuser

ENTRYPOINT ["haa"]
CMD ["--help"]