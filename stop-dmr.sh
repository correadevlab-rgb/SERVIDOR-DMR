#!/bin/bash

BASE="$HOME/Documentos/SERVIDOR-DMR"
CONTROL_DIR="$BASE/dmr-control-center"
CONTROL_PID="$CONTROL_DIR/logs/control-center.pid"

stop_pid_file() {
  local pid_file="$1"
  if [ -s "$pid_file" ]; then
    local pid
    pid="$(cat "$pid_file")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
    rm -f "$pid_file"
  fi
}

echo "Parando HBLink..."
pkill -f "bridge.py"

echo "Parando IPSC2HBP..."
pkill -f "ipsc2hbp.py"

echo "Parando Hytera Bridge..."
pkill -f "hytera-homebrew-bridge.py"

echo "Parando DMR Control Center..."
stop_pid_file "$CONTROL_PID"
pkill -f "$CONTROL_DIR/venv/bin/uvicorn app:app" 2>/dev/null

echo "Tudo parado."
