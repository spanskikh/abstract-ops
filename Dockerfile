FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    AUDIT_DB_PATH=/app/data/abstract_audit.duckdb \
    OLLAMA_URL=http://host.docker.internal:11434 \
    OLLAMA_MODEL=qwen2.5-coder:7b \
    OFFLINE_DEMO=1

WORKDIR /app

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --create-home --shell /bin/bash appuser

COPY pyproject.toml README.md CHANGELOG.md ./
COPY src/ ./src/
COPY tests/ ./tests/
COPY docs/ ./docs/
COPY scripts/ ./scripts/
COPY .github/ ./.github/

RUN pip install --upgrade pip \
    && pip install --no-cache-dir -e ".[dev]" \
    && mkdir -p /app/data /app/logs \
    && chown -R appuser:appuser /app

USER appuser

CMD ["python", "-m", "abstract_ops.cegis", "--offline-demo"]
