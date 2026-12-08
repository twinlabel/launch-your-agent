FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends bash ca-certificates curl file jq poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY runner.py weekly_workflow.py service_health.py schedule_entrypoint.py overview.py send_outbox.py tools.json ./
COPY prompts/ ./prompts/

RUN useradd --system --uid 10001 agent \
    && chown -R agent:agent /app
USER 10001:10001

ENTRYPOINT ["python", "schedule_entrypoint.py"]
