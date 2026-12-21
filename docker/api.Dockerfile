FROM node:24-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS runtime
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.8
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
RUN groupadd --gid 10001 caseproof && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin caseproof
COPY packages/ /app/packages/
COPY domains/ /app/domains/
COPY application/ /app/application/
COPY infrastructure/ /app/infrastructure/
COPY apps/ /app/apps/
COPY contracts/ /app/contracts/
COPY --from=frontend-builder /frontend/dist /app/frontend/dist

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/tmp \
    CASEPROOF_WORKSPACE_DIR=/app/frontend/dist

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).read()"]
CMD ["uvicorn", "--factory", "apps.api.packaged_entry:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
