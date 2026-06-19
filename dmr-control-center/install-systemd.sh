#!/bin/bash
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ ! -f "$BASE/dmr.env" ]; then
  cp "$BASE/dmr.env.example" "$BASE/dmr.env"
  echo "Criado $BASE/dmr.env. Revise WEBPTT_RADIO_ID e codecs quando precisar."
fi

sudo cp "$BASE/systemd/"*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable hblink.service ipsc2hbp.service hytera.service dmr-control-center.service

echo "Instalado. Para iniciar:"
echo "sudo systemctl start hblink.service ipsc2hbp.service hytera.service dmr-control-center.service"

