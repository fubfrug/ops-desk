# The ops-desk runner. It ships only `runner` and the shared `runner_protocol`, never the core
# (ADR 0004, ADR 0007). It installs only the `runner` dependency group from the lock file.
FROM python:3.14-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    OPS_DESK_RUNNER_HOME=/var/lib/ops-desk-runner

# The read-only SSH tool calls the system `ssh` binary (ADR 0018). The runbook PR tool calls
# `git`, which signs commits with `ssh-keygen` (ADR 0020).
RUN apt-get update \
    && apt-get install --yes --no-install-recommends openssh-client git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# uv is mounted only for this step, so it does not ship in the image.
COPY pyproject.toml uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.11.7,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --only-group runner

COPY runner_protocol ./runner_protocol
COPY runner ./runner

RUN useradd --system --no-create-home runner \
    && mkdir -p /var/lib/ops-desk-runner \
    && chown runner /var/lib/ops-desk-runner \
    && chmod 700 /var/lib/ops-desk-runner
USER runner

CMD ["python", "-m", "runner", "run"]
