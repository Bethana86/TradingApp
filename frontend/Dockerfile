# ==============================================================================
# NiftyAI Frontend - Multi-Stage Production Dockerfile
# ==============================================================================
# Stage 1 compiles the React + Vite + Tailwind SPA with Node 20.
# Stage 2 serves static assets and proxies /api and /ws via Nginx Alpine.
# ==============================================================================

# ------------------------------------------------------------------------------
# Stage 1: Node 20 Build
# ------------------------------------------------------------------------------
FROM node:20-alpine AS builder

WORKDIR /app

# Optional build-time overrides for Vite client bundle
ARG VITE_API_BASE_URL=/api
ARG VITE_WS_URL=
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_WS_URL=${VITE_WS_URL}

# Install dependencies with lockfile when present for deterministic builds
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then \
      npm ci --no-audit --no-fund; \
    else \
      npm install --no-audit --no-fund; \
    fi

# Copy frontend source and build production bundle into /app/dist
COPY . .
RUN npm run build

# ------------------------------------------------------------------------------
# Stage 2: Nginx Alpine Serve
# ------------------------------------------------------------------------------
FROM nginx:1.27-alpine AS runtime

# Remove default Nginx welcome page
RUN rm -rf /usr/share/nginx/html/*

# Copy built SPA bundle and Nginx site config
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Runtime entrypoint hook to adapt Cloud Run's $PORT and $BACKEND_URL env vars
# while keeping frontend/nginx.conf valid standalone Nginx syntax for local use.
RUN cat <<'EOF' > /docker-entrypoint.d/99-niftyai-runtime.sh
#!/bin/sh
set -eu

CONF="/etc/nginx/conf.d/default.conf"
LISTEN_PORT="${PORT:-8080}"

# Update listening port when Cloud Run or compose specifies PORT
sed -i "s/listen[[:space:]]\+8080;/listen ${LISTEN_PORT};/g" "$CONF"

# Override default Docker Compose backend upstream when BACKEND_URL is set
if [ -n "${BACKEND_URL:-}" ]; then
  CLEAN_BACKEND_URL="${BACKEND_URL%/}"
  sed -i "s|http://backend:8000|${CLEAN_BACKEND_URL}|g" "$CONF"
fi
EOF
RUN chmod +x /docker-entrypoint.d/99-niftyai-runtime.sh

EXPOSE 8080

# Lightweight health check against Nginx's dedicated health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- "http://127.0.0.1:${PORT:-8080}/nginx-health" >/dev/null 2>&1 || exit 1

CMD ["nginx", "-g", "daemon off;"]
