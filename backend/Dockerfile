# TrainTrack Backend — Production Dockerfile (Python 3.12 + Playwright Chromium)
# Base image matches pinned playwright==1.52.0 in requirements-prod.txt exactly.
FROM mcr.microsoft.com/playwright/python:v1.52.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Install pinned Python 3.12 production dependencies first for optimal layer caching.
COPY requirements-prod.txt /app/requirements-prod.txt
RUN pip install --no-cache-dir -r /app/requirements-prod.txt

# Copy only required runtime application files (never .env, venv, debug HTML, or tests).
COPY --chown=pwuser:pwuser alembic.ini /app/alembic.ini
COPY --chown=pwuser:pwuser alembic /app/alembic
COPY --chown=pwuser:pwuser app /app/app
COPY --chown=pwuser:pwuser data /app/data

# Ensure Playwright cache and runtime data directories are accessible to non-root user.
RUN mkdir -p /app/data && chown -R pwuser:pwuser /app && chmod -R a+rx /ms-playwright

USER pwuser

EXPOSE 8000

# Periodic liveness check uses /system/health (no SQL query, safe for Neon scale-to-zero).
# For self-hosted DB deployments, docker-compose.prod.yml overrides this with /system/health/ready.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/system/health', timeout=5)" || exit 1

# Single Uvicorn worker required while NTES scheduler runs in-process without cross-process locking.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=*", "--timeout-graceful-shutdown", "30"]
