# ==============================================================================
# NiftyAI Backend - Multi-Stage Production Dockerfile
# ==============================================================================
# Builds a minimal, non-root Python 3.12 runtime image using uv for fast,
# reproducible dependency resolution and an isolated virtual environment.
# ==============================================================================

# ------------------------------------------------------------------------------
# Stage 1: Dependency Builder
# ------------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_NO_CACHE=1 \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

# Install minimal build toolchain for any Python packages with C extensions
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install uv and create an isolated virtual environment outside /app so local
# dev volume mounts (./backend:/app) do not shadow installed packages.
RUN pip install --no-cache-dir uv \
    && uv venv /opt/venv

# Copy dependency manifest first for optimal Docker layer caching
COPY pyproject.toml uv.lock* ./

# Install production dependencies into /opt/venv
RUN uv pip install --python /opt/venv/bin/python --no-cache -r pyproject.toml

# Copy application source and operational scripts
COPY . .

# ------------------------------------------------------------------------------
# Stage 2: Minimal Production Runtime
# ------------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    UVICORN_WORKERS=1

WORKDIR /app

# Install minimal runtime OS packages (CA certs + OpenMP runtime for ML libs)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Create unprivileged service user and group
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --shell /usr/sbin/nologin --create-home appuser

# Copy compiled virtualenv (binaries + site-packages) and application files
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chown=appuser:appuser /app /app

# Run container as non-root user
USER appuser

EXPOSE 8000

# Container healthcheck using stdlib urllib (avoids shipping curl in final image)
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=3)" || exit 1

# Use exec so uvicorn receives SIGTERM directly for graceful Cloud Run shutdown;
# honors Cloud Run's injected $PORT while defaulting to 8000 for local runs.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${UVICORN_WORKERS:-1} --proxy-headers --forwarded-allow-ips='*'"]
