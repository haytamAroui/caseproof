FROM python:3.11-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
      poppler-utils \
      tesseract-ocr \
      tesseract-ocr-nld \
      tesseract-ocr-fra \
      tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.8
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
RUN groupadd --gid 10002 ocrworker && useradd --uid 10002 --gid 10002 --no-create-home --shell /usr/sbin/nologin ocrworker
COPY packages/ /app/packages/
COPY application/ /app/application/
COPY infrastructure/ /app/infrastructure/
COPY apps/api/log_redaction.py /app/apps/api/log_redaction.py
COPY apps/ocr_worker/ /app/apps/ocr_worker/

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TMPDIR=/tmp

USER 10002:10002
EXPOSE 8001
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/healthz', timeout=3).read()"]
CMD ["uvicorn", "--factory", "apps.ocr_worker.server:create_app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log", "--no-server-header"]
