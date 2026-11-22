# The ops-desk runner. It ships only the `runner` package, never the core (ADR 0004).
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY runner ./runner

RUN useradd --system --no-create-home runner
USER runner

CMD ["python", "-m", "runner"]
