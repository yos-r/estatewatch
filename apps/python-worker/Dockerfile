FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/apps/python-worker
COPY apps/python-worker/pyproject.toml .
COPY apps/python-worker/estatewatch ./estatewatch
RUN python -m pip install --no-cache-dir '.[test]' && python -m pip check
COPY apps/python-worker/tests ./tests
COPY shared /app/shared
CMD ["python", "-m", "estatewatch", "--help"]
