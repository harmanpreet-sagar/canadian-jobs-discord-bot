#!/usr/bin/env bash
#
# One-time (and safe to re-run) setup for the job-alert bot on an Ubuntu VM,
# e.g. an Oracle Cloud Always Free instance.
#
# Run from anywhere as the user that should own the bot (e.g. "ubuntu"):
#     bash ~/jobbot/deploy/setup-oracle.sh
#
# It will:
#   1. install Python, venv and git with apt,
#   2. create the virtual environment in <project>/.venv and install requirements,
#   3. install the systemd service (jobbot.service) and enable it at boot,
#   4. start/restart the service if .env exists.
#
set -euo pipefail

# --- Paths: the project folder is the parent of this script's folder ------
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="$(id -un)"
SERVICE_SRC="$PROJECT_DIR/deploy/jobbot.service"
SERVICE_DST="/etc/systemd/system/jobbot.service"

if [[ "$RUN_USER" == "root" ]]; then
    echo "Run this as your normal user (e.g. ubuntu), not with sudo; it calls sudo itself." >&2
    exit 1
fi

echo "Project folder: $PROJECT_DIR"
echo "Service user:   $RUN_USER"

# --- 1. System packages ----------------------------------------------------
echo "==> Installing system packages"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv python3-pip git

# --- 2. Virtual environment and Python dependencies -----------------------
echo "==> Setting up the virtual environment"
if [[ ! -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    python3 -m venv "$PROJECT_DIR/.venv"
fi
"$PROJECT_DIR/.venv/bin/python" -m pip install --upgrade pip
"$PROJECT_DIR/.venv/bin/python" -m pip install -r "$PROJECT_DIR/requirements.txt"

# --- 3. systemd service -----------------------------------------------------
# Copy the unit file, substituting the real project path and user for the
# /home/ubuntu/jobbot and ubuntu placeholders.
echo "==> Installing systemd service"
sed -e "s|/home/ubuntu/jobbot|$PROJECT_DIR|g" \
    -e "s|^User=.*|User=$RUN_USER|" \
    "$SERVICE_SRC" | sudo tee "$SERVICE_DST" > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable jobbot

# --- 4. Start (only once secrets are in place) ----------------------------
if [[ -f "$PROJECT_DIR/.env" ]]; then
    echo "==> Starting jobbot"
    sudo systemctl restart jobbot
    sleep 2
    sudo systemctl --no-pager --lines=10 status jobbot || true
    echo
    echo "Done. Follow the logs with:  journalctl -u jobbot -f"
else
    echo
    echo "No .env found in $PROJECT_DIR - the service is installed but NOT started."
    echo "Create it (cp .env.example .env && nano .env), then run:  sudo systemctl restart jobbot"
fi
