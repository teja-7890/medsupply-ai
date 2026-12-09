# One container: builds the React frontend, then serves it and the FastAPI backend from the same origin.
# Base images are pinned to exact releases; Python dependencies are installed from a hash-locked file.

# ---- stage 1: build the web app (install scripts disabled; nothing from this stage runs in production) ----
FROM node:22.23.5-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- stage 2: run the API as an unprivileged user ----
FROM python:3.12.16-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STATIC_DIR=/app/frontend/dist ENABLE_RESET=true TRUSTED_PROXY_HOPS=1
WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --require-hashes -r backend/requirements.txt && useradd --create-home --uid 10001 appuser
COPY --chown=appuser:appuser backend/app ./backend/app
COPY --from=web --chown=appuser:appuser /web/dist ./frontend/dist
USER appuser
WORKDIR /app/backend
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8080\")}/api/health', timeout=4)"]
# The platform's proxy is trusted for the client address via TRUSTED_PROXY_HOPS (see app/security.py),
# so uvicorn's own forwarded-header handling stays off.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-server-header"]
