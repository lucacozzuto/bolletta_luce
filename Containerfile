# syntax=docker/dockerfile:1
# Compatibile con Apple `container` su macOS (arm64), Docker e Podman.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY esempi ./esempi

RUN uv sync --frozen --no-dev && \
    useradd --create-home --uid 10001 bolletta && \
    mkdir -p /dati /uscita /cache && \
    chown -R bolletta:bolletta /app /dati /uscita /cache

USER bolletta

ENTRYPOINT ["bolletta-luce"]
CMD ["--help"]
