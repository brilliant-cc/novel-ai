# Literary AI production container. Runtime data must be mounted outside the image.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src \
    LITERARY_AI_DEPLOYMENT_MODE=server \
    LITERARY_AI_HOST=0.0.0.0 \
    LITERARY_AI_PORT=8765 \
    LITERARY_AI_VAULT_DIR=/mnt/literary-ai/vault \
    LITERARY_AI_DATA_DIR=/mnt/literary-ai/data \
    LITERARY_AI_SESSION_FILE=/mnt/literary-ai/data/sessions.json

WORKDIR /app

ARG LITERARY_AI_UID=10001
ARG LITERARY_AI_GID=10001

RUN groupadd --system --gid ${LITERARY_AI_GID} literary \
    && useradd --system --uid ${LITERARY_AI_UID} --gid ${LITERARY_AI_GID} --home-dir /app literary \
    && mkdir -p /mnt/literary-ai/vault /mnt/literary-ai/data \
    && chown -R literary:literary /app /mnt/literary-ai

COPY --chown=literary:literary pyproject.toml README.md ./
COPY --chown=literary:literary src ./src
COPY --chown=literary:literary prompts ./prompts
COPY --chown=literary:literary examples ./examples

USER literary
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=3).read()"

CMD ["python", "-m", "literary_ai.cli", "--root", "/app"]
