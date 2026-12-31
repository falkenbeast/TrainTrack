# TrainTrack Backend — Optimized Multi-Stage Cloud Run Dockerfile
# Target: Python 3.12 (linux/amd64), Chromium headless shell ONLY, non-root execution.
# All runtime Python dependencies in requirements-prod.txt are preserved unchanged.

# ---------- Stage 1: Builder (Python venv + Chromium headless shell) ----------
FROM python:3.12-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

WORKDIR /build
COPY requirements-prod.txt /build/requirements-prod.txt
RUN pip install --no-cache-dir -r /build/requirements-prod.txt && \
    mkdir -p /ms-playwright && \
    playwright install --only-shell chromium && \
    rm -rf /ms-playwright/ffmpeg-* /root/.cache /tmp/* && \
    find /opt/venv -type d -name "__pycache__" -exec rm -rf {} + && \
    find /opt/venv -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete


# ---------- Stage 2: Minimal Runtime ----------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PORT=8080

# Install ONLY the exact shared libraries required by Chromium headless_shell
# (omits xvfb, CJK/emoji/Thai font suites, Firefox/WebKit deps, and build tools).
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        fonts-liberation \
        libasound2 \
        libatk-bridge2.0-0 \
        libatk1.0-0 \
        libatspi2.0-0 \
        libcairo2 \
        libcups2 \
        libdbus-1-3 \
        libdrm2 \
        libfontconfig1 \
        libfreetype6 \
        libgbm1 \
        libglib2.0-0 \
        libnspr4 \
        libnss3 \
        libpango-1.0-0 \
        libx11-6 \
        libxcb1 \
        libxcomposite1 \
        libxdamage1 \
        libxext6 \
        libxfixes3 \
        libxkbcommon0 \
        libxrandr2 && \
    rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/man/* /usr/share/info/* /var/cache/apt/* /tmp/*

# Create non-root runtime user.
RUN groupadd --gid 1000 pwuser && \
    useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash pwuser

WORKDIR /app

# Copy prebuilt Python venv and Chromium headless shell only.
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chmod=0755 /ms-playwright /ms-playwright

# Copy only required runtime application files (never .env, venv, debug HTML, or tests).
COPY --chown=pwuser:pwuser alembic.ini /app/alembic.ini
COPY --chown=pwuser:pwuser alembic /app/alembic
COPY --chown=pwuser:pwuser app /app/app
COPY --chown=pwuser:pwuser data /app/data

RUN mkdir -p /app/data && chown -R pwuser:pwuser /app && chmod -R a+rX /ms-playwright

USER pwuser

EXPOSE 8080

# Periodic liveness check uses /system/health (no SQL query, safe for Neon scale-to-zero).
# Honors PORT dynamically so both Cloud Run (8080) and Compose (8000) work cleanly.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8080'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/system/health', timeout=5)" || exit 1

# Single Uvicorn worker required while NTES scheduler runs in-process without cross-process locking.
# `exec` ensures SIGTERM goes directly to Uvicorn for graceful shutdown.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 30"]
