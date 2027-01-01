#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "شغّل الأمر بصلاحية root أو sudo."; exit 1; }
APP_DIR="/opt/radius-manager-pro"
DATA_DIR="/var/lib/radius-manager-pro"
ENV_FILE="/etc/radius-manager-pro.env"
REPO="https://github.com/Muhannad2026/RADIUS-MANAGER-PRO.git"
BRANCH="${RMP_UPDATE_BRANCH:-feature/pppoe-hotspot-real-integration}"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y git curl openssl sudo python3 python3-venv python3-pip freeradius freeradius-mysql mariadb-server
if [[ -d "$APP_DIR/.git" ]]; then
  git -C "$APP_DIR" fetch --prune origin "$BRANCH"
  if git -C "$APP_DIR" show-ref --verify --quiet "refs/heads/$BRANCH"; then
    git -C "$APP_DIR" checkout "$BRANCH"
  else
    git -C "$APP_DIR" checkout -b "$BRANCH" "origin/$BRANCH"
  fi
  git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
else
  git clone --branch "$BRANCH" "$REPO" "$APP_DIR"
fi
if ! id -u rmpapp >/dev/null 2>&1; then
  useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin rmpapp
fi
install -d -o rmpapp -g rmpapp -m 0750 "$DATA_DIR"
chown -R rmpapp:rmpapp "$DATA_DIR"
if [[ ! -f "$ENV_FILE" ]]; then
cat > "$ENV_FILE" <<EOF
RMP_ADMIN_USER=admin
RMP_ADMIN_PASSWORD=$(openssl rand -hex 24)
RMP_SESSION_SECRET=$(openssl rand -hex 48)
RMP_DB_PATH=$DATA_DIR/app.db
RMP_RADIUS_DB_HOST=127.0.0.1
RMP_RADIUS_DB_PORT=3306
RMP_RADIUS_DB_NAME=radius
RMP_RADIUS_DB_USER=radiusapp
RMP_RADIUS_DB_PASSWORD=$(openssl rand -hex 32)
EOF
chmod 0600 "$ENV_FILE"
fi
chown root:rmpapp "$ENV_FILE"
chmod 0640 "$ENV_FILE"
set -a
. "$ENV_FILE"
set +a
: "${RMP_RADIUS_DB_PASSWORD:?RMP_RADIUS_DB_PASSWORD is required}"
systemctl enable --now mariadb
mysql -uroot <<SQL
CREATE DATABASE IF NOT EXISTS radius CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${RMP_RADIUS_DB_USER}'@'localhost' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
ALTER USER '${RMP_RADIUS_DB_USER}'@'localhost' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
CREATE USER IF NOT EXISTS '${RMP_RADIUS_DB_USER}'@'127.0.0.1' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
ALTER USER '${RMP_RADIUS_DB_USER}'@'127.0.0.1' IDENTIFIED BY '${RMP_RADIUS_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON radius.* TO '${RMP_RADIUS_DB_USER}'@'localhost';
GRANT ALL PRIVILEGES ON radius.* TO '${RMP_RADIUS_DB_USER}'@'127.0.0.1';
FLUSH PRIVILEGES;
SQL
RADIUS_SCHEMA="/etc/freeradius/3.0/mods-config/sql/main/mysql/schema.sql"
[[ -f "$RADIUS_SCHEMA" ]] || { echo "لم يتم العثور على مخطط FreeRADIUS القياسي: $RADIUS_SCHEMA"; exit 1; }
mysql -uroot radius < "$RADIUS_SCHEMA"
mysql -uroot radius < "$APP_DIR/database/schema.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/002_service_types_and_router_credentials.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/003_router_setup_mode.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/004_billing_and_dashboard_fields.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/005_admin_users_and_roles.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/006_enforce_subscriber_service_type.sql"
mysql -uroot radius < "$APP_DIR/database/migrations/007_subscriber_data_usage.sql"
cat > /etc/freeradius/3.0/mods-available/sql <<EOF
sql {
 driver = "rlm_sql_mysql"
 dialect = "mysql"
 server = "localhost"
 port = 3306
 login = "$RMP_RADIUS_DB_USER"
 password = "$RMP_RADIUS_DB_PASSWORD"
 radius_db = "radius"
 acct_table1 = "radacct"
 acct_table2 = "radacct"
 postauth_table = "radpostauth"
 authcheck_table = "radcheck"
 authreply_table = "radreply"
 groupcheck_table = "radgroupcheck"
 groupreply_table = "radgroupreply"
 usergroup_table = "radusergroup"
 read_clients = yes
 client_table = "nas"
 \$INCLUDE \${modconfdir}/\${.:name}/\${dialect}/queries.conf
}
EOF
ln -sfn ../mods-available/sql /etc/freeradius/3.0/mods-enabled/sql
for site in /etc/freeradius/3.0/sites-enabled/default /etc/freeradius/3.0/sites-enabled/inner-tunnel; do
 if [[ -f "$site" ]]; then sed -i -E 's/^([[:space:]]*)#[[:space:]]*(-?sql[[:space:]]*)$/\1\2/' "$site"; fi
done
chown root:freerad /etc/freeradius/3.0/mods-available/sql
chmod 0640 /etc/freeradius/3.0/mods-available/sql
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"
install -o root -g root -m 0755 "$APP_DIR/scripts/rmp-privileged-action" /usr/local/sbin/rmp-privileged-action
cat > /etc/sudoers.d/radius-manager-pro <<EOF
rmpapp ALL=(root) NOPASSWD: /usr/local/sbin/rmp-privileged-action update, /usr/local/sbin/rmp-privileged-action restart-freeradius
EOF
chmod 0440 /etc/sudoers.d/radius-manager-pro
visudo -cf /etc/sudoers.d/radius-manager-pro
cat > /etc/systemd/system/radius-manager-pro.service <<EOF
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
ReadWritePaths=$DATA_DIR
[Install]
WantedBy=multi-user.target
EOF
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
freeradius -XC
systemctl daemon-reload
systemctl enable --now mariadb freeradius radius-manager-pro radius-manager-pro-expire.timer
echo "اكتمل إعداد قاعدة البيانات ووحدة SQL ولوحة الإدارة."
echo "اسم مستخدم لوحة الإدارة: $RMP_ADMIN_USER"
echo "بيانات الدخول محفوظة في: $ENV_FILE"
echo "اللوحة محلية على 127.0.0.1:8080؛ لا تفتح المنفذ 8080 للعامة."
