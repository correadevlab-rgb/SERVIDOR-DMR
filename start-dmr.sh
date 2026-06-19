#!/bin/bash

BASE="$HOME/Documentos/SERVIDOR-DMR"
LOGS="$BASE/logs"
CERTS="$BASE/certs"
ENV_FILE="$BASE/dmr-control-center/dmr.env"
CONTROL_DIR="$BASE/dmr-control-center"
CONTROL_LOGS="$CONTROL_DIR/logs"

if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

WEBPTT_ENABLED="${WEBPTT_ENABLED:-1}"
WEBPTT_INTERFACE="${WEBPTT_INTERFACE:-0.0.0.0}"
WEBPTT_PORT="${WEBPTT_PORT:-8080}"
WEBPTT_HTTPS_PORT="${WEBPTT_HTTPS_PORT:-8443}"
WEBPTT_TOKEN="${WEBPTT_TOKEN:-}"
WEBPTT_CODEC_COMMAND="${WEBPTT_CODEC_COMMAND:-}"
WEBPTT_CODEC_OUTPUT="${WEBPTT_CODEC_OUTPUT:-ambe49}"
WEBPTT_DECODE_COMMAND="${WEBPTT_DECODE_COMMAND:-/opt/ambe/dmr72-to-pcm}"
WEBPTT_RADIO_ID="${WEBPTT_RADIO_ID:-}"
WEBPTT_TX_SYSTEM="${WEBPTT_TX_SYSTEM:-MASTER-1}"
WEBPTT_TX_SLOT="${WEBPTT_TX_SLOT:-1}"
WEBPTT_HOST_IP="$(hostname -I | awk '{print $1}')"
WEBPTT_SSL_CERT="${WEBPTT_SSL_CERT:-$CERTS/webptt.crt}"
WEBPTT_SSL_KEY="${WEBPTT_SSL_KEY:-$CERTS/webptt.key}"
HBLINK_LOG_LEVEL="${HBLINK_LOG_LEVEL:-INFO}"
IPSC2HBP_LOG_LEVEL="${IPSC2HBP_LOG_LEVEL:-INFO}"
DMR_LOGS_ENABLED="${DMR_LOGS_ENABLED:-0}"
CONTROL_CENTER_ENABLED="${CONTROL_CENTER_ENABLED:-1}"
CONTROL_CENTER_INTERFACE="${CONTROL_CENTER_INTERFACE:-0.0.0.0}"
CONTROL_CENTER_PORT="${CONTROL_CENTER_PORT:-8090}"

mkdir -p "$LOGS"
mkdir -p "$CERTS"
mkdir -p "$CONTROL_LOGS"

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_HTTPS_PORT" ]; then
  if [ ! -s "$WEBPTT_SSL_CERT" ] || [ ! -s "$WEBPTT_SSL_KEY" ]; then
    echo "Gerando certificado local para WebPTT HTTPS..."
    openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 3650 \
      -keyout "$WEBPTT_SSL_KEY" \
      -out "$WEBPTT_SSL_CERT" \
      -subj "/CN=$WEBPTT_HOST_IP" \
      -addext "subjectAltName=IP:$WEBPTT_HOST_IP,IP:127.0.0.1,DNS:localhost" >/dev/null 2>&1
    chmod 600 "$WEBPTT_SSL_KEY"
  fi
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_CODEC_COMMAND" ]; then
  CODEC_BIN="${WEBPTT_CODEC_COMMAND%% *}"
  if [ ! -x "$CODEC_BIN" ]; then
    echo "AVISO: encoder AMBE nao encontrado ou sem permissao: $CODEC_BIN"
    echo "       WebPTT vai subir sem TX de voz. Instale o encoder e rode novamente para liberar PTT."
    WEBPTT_CODEC_COMMAND=""
  elif [ -z "$WEBPTT_RADIO_ID" ]; then
    echo "ERRO: WEBPTT_CODEC_COMMAND exige WEBPTT_RADIO_ID."
    echo "Exemplo: WEBPTT_RADIO_ID=1234567 WEBPTT_CODEC_COMMAND='/opt/ambe/pcm-to-ambe49' ./start-dmr.sh"
    exit 1
  fi
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_DECODE_COMMAND" ]; then
  DECODE_BIN="${WEBPTT_DECODE_COMMAND%% *}"
  if [ ! -x "$DECODE_BIN" ]; then
    echo "AVISO: decoder AMBE nao encontrado ou sem permissao: $DECODE_BIN"
    echo "       WebPTT vai subir sem audio RX."
    WEBPTT_DECODE_COMMAND=""
  fi
fi

start_service() {
  local label="$1"
  local workdir="$2"
  local log_file="$3"
  local pid_file="$4"
  shift 4

  local output="/dev/null"
  if [ "$DMR_LOGS_ENABLED" = "1" ]; then
    output="$log_file"
  fi

  (
    cd "$workdir" || exit 1
    setsid "$@" > "$output" 2>&1 < /dev/null &
    echo "$!" > "$pid_file"
  )
}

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

pkill -f "bridge.py" 2>/dev/null
pkill -f "ipsc2hbp.py" 2>/dev/null
pkill -f "hytera-homebrew-bridge.py" 2>/dev/null
stop_pid_file "$CONTROL_LOGS/control-center.pid"
pkill -f "$CONTROL_DIR/venv/bin/uvicorn app:app" 2>/dev/null

sleep 2

HBLINK_ARGS=(
  "$BASE/hblink3/venv/bin/python3"
  bridge.py
  -c hblink.cfg
  -r rules.py
  -l "$HBLINK_LOG_LEVEL"
)

if [ "$WEBPTT_ENABLED" = "1" ]; then
  HBLINK_ARGS+=(
    --webptt
    --webptt-interface "$WEBPTT_INTERFACE"
    --webptt-port "$WEBPTT_PORT"
    --webptt-tx-system "$WEBPTT_TX_SYSTEM"
    --webptt-tx-slot "$WEBPTT_TX_SLOT"
  )
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_HTTPS_PORT" ]; then
  HBLINK_ARGS+=(
    --webptt-https-port "$WEBPTT_HTTPS_PORT"
    --webptt-ssl-cert "$WEBPTT_SSL_CERT"
    --webptt-ssl-key "$WEBPTT_SSL_KEY"
  )
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_TOKEN" ]; then
  HBLINK_ARGS+=(--webptt-token "$WEBPTT_TOKEN")
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_CODEC_COMMAND" ]; then
  HBLINK_ARGS+=(
    --webptt-codec-command "$WEBPTT_CODEC_COMMAND"
    --webptt-codec-output "$WEBPTT_CODEC_OUTPUT"
  )
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_DECODE_COMMAND" ]; then
  HBLINK_ARGS+=(--webptt-decode-command "$WEBPTT_DECODE_COMMAND")
fi

if [ "$WEBPTT_ENABLED" = "1" ] && [ -n "$WEBPTT_RADIO_ID" ]; then
  HBLINK_ARGS+=(--webptt-radio-id "$WEBPTT_RADIO_ID")
fi

start_service "HBLink" "$BASE/hblink3" "$LOGS/hblink.log" "$LOGS/hblink.pid" "${HBLINK_ARGS[@]}"

sleep 3

start_service "IPSC2HBP Motorola" "$BASE/ipsc2hbp" "$LOGS/ipsc2hbp.log" "$LOGS/ipsc2hbp.pid" \
  "$BASE/ipsc2hbp/venv/bin/python3" ipsc2hbp.py --log-level "$IPSC2HBP_LOG_LEVEL"

sleep 3

start_service "Hytera Homebrew Bridge" "$BASE/Hytera_Homebrew_Bridge" "$LOGS/hytera.log" "$LOGS/hytera.pid" \
  "$BASE/Hytera_Homebrew_Bridge/venv/bin/python3" bin/hytera-homebrew-bridge.py settings.ini

if [ "$CONTROL_CENTER_ENABLED" = "1" ]; then
  if [ ! -x "$CONTROL_DIR/venv/bin/uvicorn" ]; then
    echo "AVISO: DMR Control Center nao iniciado: uvicorn nao encontrado em $CONTROL_DIR/venv/bin/uvicorn"
  else
    start_service "DMR Control Center" "$CONTROL_DIR" "$CONTROL_LOGS/control-center.log" "$CONTROL_LOGS/control-center.pid" \
      "$CONTROL_DIR/venv/bin/uvicorn" app:app --host "$CONTROL_CENTER_INTERFACE" --port "$CONTROL_CENTER_PORT"
  fi
fi

if [ "$WEBPTT_ENABLED" = "1" ]; then
  echo "WebPTT HTTP:  http://$WEBPTT_HOST_IP:$WEBPTT_PORT/"
  if [ -n "$WEBPTT_HTTPS_PORT" ]; then
    echo "WebPTT HTTPS: https://$WEBPTT_HOST_IP:$WEBPTT_HTTPS_PORT/"
  fi
fi

if [ "$CONTROL_CENTER_ENABLED" = "1" ]; then
  echo "DMR Control Center: http://$WEBPTT_HOST_IP:$CONTROL_CENTER_PORT/"
fi
