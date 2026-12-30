FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
WORKDIR /app/apps/python-worker
COPY apps/python-worker/pyproject.toml .
COPY apps/python-worker/estatewatch ./estatewatch
RUN python -m pip install --no-cache-dir '.[test,playwright]' \
    && python -m pip check \
    && python -m playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY apps/python-worker/tests ./tests
COPY shared /app/shared
CMD ["python", "-m", "estatewatch", "--help"]
