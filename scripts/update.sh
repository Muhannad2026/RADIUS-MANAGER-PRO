#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/radius-manager-pro"
ENV_FILE="/etc/radius-manager-pro.env"
LOG_FILE="/var/log/radius-manager-pro-update.log"
BRANCH="${RMP_UPDATE_BRANCH:-main}"

touch "$LOG_FILE"
chown root:rmpapp "$LOG_FILE"
chmod 0640 "$LOG_FILE"
exec >>"$LOG_FILE" 2>&1

UPDATE_FINISHED=0
PROGRESS_FILE="/run/radius-manager-pro-update.progress"
progress() {
  printf "%s|%s|%s\n" "$1" "$2" "$3" > "$PROGRESS_FILE"
  echo "PROGRESS: $1% - $2"
}
on_exit() {
  local rc=$?
  if [[ $rc -ne 0 && $UPDATE_FINISHED -eq 0 ]]; then
    echo "===== Update failed: exit code $rc at $(date -Is) ====="
    progress 0 "فشل التحديث" failed
  fi
}
trap on_exit EXIT

echo "===== Update started: $(date -Is) ====="
progress 3 "بدء التحديث" running

if [[ $EUID -ne 0 ]]; then
  echo "ERROR: updater must run as root"
  exit 1
fi
if [[ ! -d "$APP_DIR/.git" ]]; then
  echo "ERROR: application Git checkout not found at $APP_DIR"
  exit 1
fi
if [[ ! -r "$ENV_FILE" ]]; then
  echo "ERROR: environment file is missing or unreadable: $ENV_FILE"
  exit 1
fi

cd "$APP_DIR"

# Only one updater may modify the checkout or restart services at a time.
exec 9>/run/lock/radius-manager-pro-update.lock
if ! flock -n 9; then
  echo "ERROR: another system update is already running"
  exit 1
fi

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "ERROR: local tracked changes detected; refusing to overwrite them"
  exit 1
fi

progress 12 "جلب ملفات النظام" running
git fetch --prune origin "$BRANCH"
progress 25 "تطبيق ملفات التحديث" running
# Update the intended deployment branch even when the server was cloned
# from main or an older temporary branch. Never force-reset local commits.
if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
  git checkout "$BRANCH"
else
  git checkout -b "$BRANCH" "origin/$BRANCH"
fi
git pull --ff-only origin "$BRANCH"

# Keep the web application unprivileged. Only the root-owned helper may
# start the updater or restart FreeRADIUS, with fixed allow-listed actions.
if ! command -v sudo >/dev/null 2>&1; then
  apt-get update
  apt-get install -y sudo
fi
if ! id -u rmpapp >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/radius-manager-pro --shell /usr/sbin/nologin rmpapp
fi
install -d -o rmpapp -g rmpapp -m 0750 /var/lib/radius-manager-pro
chown -R rmpapp:rmpapp /var/lib/radius-manager-pro
chown root:rmpapp "$ENV_FILE"
chmod 0640 "$ENV_FILE"
install -o root -g root -m 0755 "$APP_DIR/scripts/rmp-privileged-action" /usr/local/sbin/rmp-privileged-action
cat > /etc/sudoers.d/radius-manager-pro <<'SUDOERS'
rmpapp ALL=(root) NOPASSWD: /usr/local/sbin/rmp-privileged-action update, /usr/local/sbin/rmp-privileged-action restart-freeradius
SUDOERS
chmod 0440 /etc/sudoers.d/radius-manager-pro
visudo -cf /etc/sudoers.d/radius-manager-pro

cat > /etc/systemd/system/radius-manager-pro.service <<UNIT
[Unit]
Description=RADIUS MANAGER PRO web application
After=network.target mariadb.service
[Service]
Type=simple
User=rmpapp
Group=rmpapp
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8080
Restart=on-failure
RestartSec=5
NoNewPrivileges=false
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=/var/lib/radius-manager-pro
[Install]
WantedBy=multi-user.target
UNIT
progress 35 "تحديث قاعدة البيانات" running

# Keep the application TCP connection (127.0.0.1) and FreeRADIUS localhost
# connection authorized with the same password from the protected env file.
if [[ ! -r "$ENV_FILE" ]]; then
  echo "ERROR: environment file not readable: $ENV_FILE"
  exit 1
fi
set -a
. "$ENV_FILE"
set +a
: "${RMP_RADIUS_DB_PASSWORD:?RMP_RADIUS_DB_PASSWORD is required}"
DB_USER="${RMP_RADIUS_DB_USER:-radiusapp}"
mysql -uroot <<SQL
CREATE DATABASE IF NOT EXISTS radius CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'localhost' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
ALTER USER '${DB_USER}'@'localhost' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
CREATE USER IF NOT EXISTS '${DB_USER}'@'127.0.0.1' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
ALTER USER '${DB_USER}'@'127.0.0.1' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON radius.* TO '${DB_USER}'@'localhost';
GRANT ALL PRIVILEGES ON radius.* TO '${DB_USER}'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL

# Take a verified database backup before applying any schema migrations.
# The temporary file is promoted only after mysqldump and gzip validation pass.
BACKUP_DIR="/var/backups/radius-manager-pro"
install -d -m 0700 "$BACKUP_DIR"
BACKUP_FILE="$BACKUP_DIR/radius-before-update-$(date +%Y%m%d-%H%M%S).sql.gz"
BACKUP_TMP="$BACKUP_FILE.tmp"
mysqldump -uroot --single-transaction --routines --triggers radius | gzip -c > "$BACKUP_TMP"
gzip -t "$BACKUP_TMP"
chmod 0600 "$BACKUP_TMP"
mv "$BACKUP_TMP" "$BACKUP_FILE"
echo "Verified pre-update database backup: $BACKUP_FILE"

mysql -uroot radius < "$APP_DIR/database/migrations/002_service_types_and_router_credentials.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/003_router_setup_mode.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/004_billing_and_dashboard_fields.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/005_admin_users_and_roles.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/006_enforce_subscriber_service_type.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/007_subscriber_data_usage.sql"
progress 52 "تثبيت متطلبات النظام" running
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

# Verify the exact database credentials and TCP path used by the dashboard,
# while running as its unprivileged service account. Never print credentials.
progress 64 "التحقق من اتصال قاعدة البيانات" running
runuser -u rmpapp --preserve-environment -- "$APP_DIR/.venv/bin/python" -c '
from app.radius_store import connection
db = connection()
try:
    cur = db.cursor()
    cur.execute("SELECT 1")
    row = cur.fetchone()
    if not row or int(row[0]) != 1:
        raise RuntimeError("database smoke test returned an unexpected result")
finally:
    db.close()
'

progress 72 "فحص إعدادات خدمة RADIUS" running
freeradius -XC
cat > /etc/systemd/system/radius-manager-pro-expire.service <<EOF
[Unit]
Description=Enforce subscriber expiry and data limits
After=network.target mariadb.service freeradius.service

[Service]
Type=oneshot
User=rmpapp
Group=rmpapp
WorkingDirectory=$APP_DIR
EnvironmentFile=/etc/radius-manager-pro.env
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/scripts/expire_subscribers.py
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true
ReadWritePaths=/var/lib/radius-manager-pro

EOF
cat > /etc/systemd/system/radius-manager-pro-expire.timer <<'EOF'
[Unit]
Description=Check expired RADIUS MANAGER PRO subscribers every minute

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=15s
Persistent=true
Unit=radius-manager-pro-expire.service

[Install]
WantedBy=timers.target
EOF

# Load every changed unit definition before starting or restarting services.
systemctl daemon-reload
progress 82 "إعادة تشغيل الخدمات" running
systemctl restart freeradius
# Let the dashboard receive the start response before restarting its web service.
echo "FreeRADIUS restarted; restarting dashboard service in 3 seconds."
sleep 3
systemctl restart radius-manager-pro
systemctl enable --now radius-manager-pro-expire.timer
progress 96 "التحقق من اكتمال التشغيل" running

# Do not mark the release as installed until all managed services and the
# local dashboard health endpoint have confirmed a successful start.
for service in freeradius radius-manager-pro radius-manager-pro-expire.timer; do
  if ! systemctl is-active --quiet "$service"; then
    echo "ERROR: required service is not active: $service"
    exit 1
  fi
done

HEALTH_OK=0
for attempt in {1..10}; do
  if curl --fail --silent --show-error --max-time 3 http://127.0.0.1:8080/health >/dev/null; then
    HEALTH_OK=1
    break
  fi
  sleep 2
done
if [[ "$HEALTH_OK" -ne 1 ]]; then
  echo "ERROR: dashboard health check failed after restart"
  exit 1
fi

echo "2.6.0" > "$APP_DIR/.installed-version"
chmod 0644 "$APP_DIR/.installed-version"
echo "===== Update completed: $(date -Is) ====="
UPDATE_FINISHED=1
progress 100 "اكتمل التحديث بنجاح" success
