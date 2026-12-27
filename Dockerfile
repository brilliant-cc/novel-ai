# 补充版重建的最小 Dockerfile（原包有 Dockerfile 但未随源码文本解出）。
# 未验证 Azure 部署；本地/容器运行前请配置口令与持久化卷，见 docs/deploy-azure-container-apps.md。
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY prompts ./prompts
COPY examples ./examples

ENV PYTHONPATH=/app/src \
    LITERARY_AI_HOST=0.0.0.0 \
    LITERARY_AI_PORT=8765 \
    LITERARY_AI_VAULT_DIR=/mnt/literary-ai/vault \
    LITERARY_AI_DATA_DIR=/mnt/literary-ai/data

EXPOSE 8765
CMD ["python", "-m", "literary_ai.cli", "--root", "/app"]
