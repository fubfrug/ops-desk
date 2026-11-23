# The ops-desk core: Django and the runner WebSocket, served by one uvicorn process (ADR 0011).
# The worker runs the same image, and its triage jobs start Claude Code (ADR 0019).

# npm fetches Claude Code's native binary for the target platform. The final image copies only
# that binary, not Node. Pin the version: an upgrade is a reviewed change, never automatic.
# npm runs on the build platform, so a multi-platform build needs no emulation for this stage.
# The package's postinstall picks the binary for the build platform, so this stage copies the
# target's binary out of its platform package instead. npm names amd64 `x64`.
FROM --platform=$BUILDPLATFORM node:22-slim AS claude-code
ARG CLAUDE_CODE_VERSION=2.1.323
ARG TARGETARCH
RUN npm_cpu="$(if [ "$TARGETARCH" = amd64 ]; then echo x64; else echo "$TARGETARCH"; fi)" \
    && npm install --global --no-fund --no-audit --os=linux --cpu="$npm_cpu" \
        "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && cp "/usr/local/lib/node_modules/@anthropic-ai/claude-code/node_modules/@anthropic-ai/claude-code-linux-${npm_cpu}/claude" \
        /claude

FROM python:3.14-slim

COPY --from=claude-code /claude /usr/local/bin/claude

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first, so code changes do not rebuild this layer. uv is mounted only for
# this step, so it does not ship in the image, and its download cache survives lock changes.
COPY pyproject.toml uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.11.7,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY manage.py ./
COPY ops_desk ./ops_desk
COPY runner_protocol ./runner_protocol

RUN useradd --system --no-create-home ops_desk
USER ops_desk

# The release workflow passes the image tag, and `/health/` reports it (ops_desk/version.py).
# Put it last, so a new version does not rebuild the layers above.
ARG OPS_DESK_VERSION=dev
ENV OPS_DESK_VERSION=${OPS_DESK_VERSION}

EXPOSE 8000

# `--proxy-headers` reads X-Forwarded-Proto and X-Forwarded-For only from the addresses in
# FORWARDED_ALLOW_IPS, which defaults to 127.0.0.1. deploy/core/compose.yaml sets it from
# OPS_DESK_TRUSTED_PROXIES.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn ops_desk.asgi:application --host 0.0.0.0 --port 8000 --lifespan off --proxy-headers"]
