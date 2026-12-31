#!/usr/bin/env bash
set -Eeuo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "شغّل الأمر بصلاحية root أو sudo."
  exit 1
fi

APP_DIR="/opt/radius-manager-pro"
DATA_DIR="/var/lib/radius-manager-pro"
ENV_FILE="/etc/radius-manager-pro.env"
REPO="https://github.com/Muhannad2026/RADIUS-MANAGER-PRO.git"

echo "== RADIUS MANAGER PRO: تجهيز Ubuntu =="
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y git python3 python3-venv python3-pip freeradius freeradius-mysql mariadb-server

if [[ -d "$APP_DIR/.git" ]]; then
  git -C "$APP_DIR" pull --ff-only
else
  git clone "$REPO" "$APP_DIR"
fi

install -d -m 0750 "$DATA_DIR"
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

if [[ ! -f "$ENV_FILE" ]]; then
  ADMIN_PASS="$(openssl rand -base64 24)"
  SESSION_KEY="$(openssl rand -hex 48)"
  cat > "$ENV_FILE" <<EOF
RMP_ADMIN_USER=admin
RMP_ADMIN_PASSWORD=$ADMIN_PASS
RMP_SESSION_SECRET=$SESSION_KEY
RMP_DB_PATH=$DATA_DIR/app.db
EOF
  chmod 0600 "$ENV_FILE"
  echo
  echo "تم إنشاء بيانات الدخول الأولية:"
  echo "اسم المستخدم: admin"
  echo "كلمة المرور: $ADMIN_PASS"
  echo "احفظها في مكان آمن؛ لن تُعرض مرة أخرى."
fi

cat > /etc/systemd/system/radius-manager-pro.service <<EOF
[Unit]
Description=RADIUS MANAGER PRO web application
After=network.target mariadb.service
[Service]
Type=simple
User=root
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8080
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$DATA_DIR
[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now mariadb freeradius radius-manager-pro
echo
echo "اكتمل تثبيت الحزم وتشغيل الخدمات."
echo "لوحة التطبيق تستمع محلياً فقط على 127.0.0.1:8080."
echo "لم يتم فتحها للإنترنت؛ فعّل HTTPS ونطاقاً قبل إتاحتها خارجياً."
echo "فحص FreeRADIUS: freeradius -XC"
echo "حالة التطبيق: systemctl status radius-manager-pro --no-pager"
