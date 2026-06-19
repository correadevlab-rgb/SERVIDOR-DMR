#!/bin/bash
BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGS="$BASE/logs"
ENV_FILE="$BASE/dmr.env"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

CONTROL_CENTER_ENABLED="${CONTROL_CENTER_ENABLED:-1}"
CONTROL_CENTER_INTERFACE="${CONTROL_CENTER_INTERFACE:-0.0.0.0}"
CONTROL_CENTER_PORT="${CONTROL_CENTER_PORT:-8090}"
HOST_IP="$(hostname -I | awk '{print $1}')"

mkdir -p "$LOGS"

if [ "$CONTROL_CENTER_ENABLED" != "1" ]; then
  echo "DMR Control Center desativado em dmr.env."
  exit 0
fi

if [ -s "$LOGS/control-center.pid" ] && kill -0 "$(cat "$LOGS/control-center.pid")" 2>/dev/null; then
  echo "DMR Control Center ja esta rodando."
  echo "http://$HOST_IP:$CONTROL_CENTER_PORT/"
  exit 0
fi

cd "$BASE" || exit 1
setsid "$BASE/venv/bin/uvicorn" app:app --host "$CONTROL_CENTER_INTERFACE" --port "$CONTROL_CENTER_PORT" > "$LOGS/control-center.log" 2>&1 < /dev/null &
echo "$!" > "$LOGS/control-center.pid"
echo "http://$HOST_IP:$CONTROL_CENTER_PORT/"
