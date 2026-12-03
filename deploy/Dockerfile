# Review web app image. Build from the repo root:  docker build -f deploy/Dockerfile -t museum-review .
# Contains code only (including the built front end). No photographs, no data/, no var/, no .env (see /.dockerignore).
# Stage 1: the React front end (webapp/). Needs network only here, at build time; the image itself has no node and loads nothing from a CDN.
FROM node:22-slim AS webapp
WORKDIR /w
COPY webapp/package.json webapp/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY webapp/ ./
RUN npm run build

FROM python:3.11-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY deploy/requirements-web.txt /tmp/requirements-web.txt
RUN /opt/venv/bin/pip install --no-compile -r /tmp/requirements-web.txt

FROM python:3.11-slim
ARG APP_UID=10001
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    REVIEW_DATA_DIR=/data \
    REVIEW_ENV=prod
RUN useradd --system --uid ${APP_UID} --no-create-home --shell /usr/sbin/nologin reviewapp \
    && mkdir -p /data /backups /app && chown reviewapp:reviewapp /data /backups
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
# Code only. The package is imported from /app (PYTHONPATH); .dockerignore removes images/private data.
COPY pyproject.toml ./
COPY museum_backend ./museum_backend
COPY cv_experiments ./cv_experiments
COPY review_server ./review_server
# The built front end only (static files, no node_modules, no sources); the server serves it at /app/ (REVIEW_WEBAPP_DIR, default /app/webapp/dist).
COPY --from=webapp /w/dist ./webapp/dist
COPY scripts/owner/backup_server.sh scripts/owner/restore_server.sh /app/scripts/
USER reviewapp
VOLUME ["/data", "/backups"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"]
CMD ["python", "-m", "review_server", "serve", "--host", "0.0.0.0", "--port", "8000"]
