#!/usr/bin/env bash
# Run on the server (Ubuntu 24.04, x86_64) after the project is copied to /opt/bookpal (see deploy/README.md).
# Installs Caddy and the Python environment, then starts the service. Safe to run again.
set -euo pipefail
cd /opt/bookpal

sudo apt-get update -y
sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl gpg
if ! command -v caddy >/dev/null; then
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
  sudo apt-get update -y && sudo apt-get install -y caddy
fi
if ! command -v uv >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh
fi

id bookpal >/dev/null 2>&1 || sudo useradd --system --home /opt/bookpal --shell /usr/sbin/nologin bookpal
sudo chown -R bookpal:bookpal /opt/bookpal
sudo -u bookpal env UV_PROJECT_ENVIRONMENT=/opt/bookpal/.venv uv sync --frozen --no-dev
# fetch the search model once, now, so the first visitor does not wait for it
sudo -u bookpal env BOOKPAL_MODEL_CACHE=/opt/bookpal/.model-cache /opt/bookpal/.venv/bin/python -c "from bookpal.ingest import embed; embed.model()"

[ -f /etc/bookpal.env ] || { echo "Create /etc/bookpal.env first (see deploy/bookpal.env.example)"; exit 1; }
sudo install -m 644 deploy/bookpal.service /etc/systemd/system/bookpal.service
sudo systemctl daemon-reload
sudo systemctl enable --now bookpal
sudo systemctl restart bookpal
echo "Now put deploy/Caddyfile (with your host) at /etc/caddy/Caddyfile and run: sudo systemctl reload caddy"
