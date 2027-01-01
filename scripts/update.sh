#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/radius-manager-pro"
LOG_FILE="/var/log/radius-manager-pro-update.log"
BRANCH="${RMP_UPDATE_BRANCH:-main}"

exec >>"$LOG_FILE" 2>&1
echo "===== Update started: $(date -Is) ====="

if [[ $EUID -ne 0 ]]; then
  echo "ERROR: updater must run as root"
  exit 1
fi
if [[ ! -d "$APP_DIR/.git" ]]; then
  echo "ERROR: application Git checkout not found at $APP_DIR"
  exit 1
fi

cd "$APP_DIR"
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "ERROR: local tracked changes detected; refusing to overwrite them"
  exit 1
fi

git fetch --prune origin "$BRANCH"
git pull --ff-only origin "$BRANCH"
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"
freeradius -XC
systemctl restart freeradius
systemctl restart radius-manager-pro

echo "===== Update completed: $(date -Is) ====="
