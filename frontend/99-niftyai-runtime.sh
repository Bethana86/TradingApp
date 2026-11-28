#!/bin/sh
set -eu

CONF="/etc/nginx/conf.d/default.conf"
LISTEN_PORT="${PORT:-8080}"

sed -i "s/listen[[:space:]]\+8080;/listen ${LISTEN_PORT};/g" "$CONF"

if [ -n "${BACKEND_URL:-}" ]; then
  CLEAN_BACKEND_URL="${BACKEND_URL%/}"
  sed -i "s|http://backend:8000|${CLEAN_BACKEND_URL}|g" "$CONF"
fi
