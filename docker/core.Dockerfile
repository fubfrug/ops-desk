# The ops-desk core: Django and the runner WebSocket, served by one uvicorn process (ADR 0011).
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first, so code changes do not rebuild this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY manage.py ./
COPY ops_desk ./ops_desk
COPY runner_protocol ./runner_protocol

RUN useradd --system --no-create-home ops_desk
USER ops_desk

EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn ops_desk.asgi:application --host 0.0.0.0 --port 8000 --lifespan off --proxy-headers"]
