#!/bin/bash
BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$BASE/logs/control-center.pid"
ENV_FILE="$BASE/dmr.env"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

CONTROL_CENTER_PORT="${CONTROL_CENTER_PORT:-8090}"

if [ -s "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    rm -f "$PID_FILE"
    echo "DMR Control Center parado."
    exit 0
  fi
fi

pkill -f "$BASE/venv/bin/uvicorn app:app" 2>/dev/null || true
pkill -f "uvicorn app:app --host .* --port $CONTROL_CENTER_PORT" 2>/dev/null || true
rm -f "$PID_FILE"
echo "DMR Control Center parado."
