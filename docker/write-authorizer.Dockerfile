FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.8
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
RUN groupadd --gid 10003 writeauth && useradd --uid 10003 --gid 10003 --no-create-home --shell /usr/sbin/nologin writeauth
COPY packages/ /app/packages/
COPY application/ /app/application/
COPY apps/api/ /app/apps/api/
COPY apps/write_authorizer/ /app/apps/write_authorizer/

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/tmp

USER 10003:10003
EXPOSE 8002
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/healthz', timeout=3).read()"]
CMD ["uvicorn", "--factory", "apps.write_authorizer.server:create_app", "--host", "0.0.0.0", "--port", "8002", "--no-access-log", "--no-server-header"]
