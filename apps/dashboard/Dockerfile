FROM node:22-bookworm-slim AS frontend
WORKDIR /web
COPY apps/dashboard/web/package*.json ./
RUN npm ci
COPY apps/dashboard/web ./
RUN npm run build

FROM estatewatch_php
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/apps/dashboard/api
COPY apps/dashboard/api/requirements.txt .
RUN python3 -m venv /opt/dashboard && /opt/dashboard/bin/pip install --no-cache-dir -r requirements.txt
COPY apps/dashboard/api ./
COPY --from=frontend /web/dist /app/apps/dashboard/dist
CMD ["/opt/dashboard/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers", "--no-access-log"]
