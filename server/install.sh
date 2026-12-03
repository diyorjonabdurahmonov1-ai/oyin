#!/bin/bash
# Qirol Shahar graffiti server: installs the service and adds an HTTPS site to Caddy.
# Run on the server as root:  curl -fsSL https://qirolshahar.github.io/server/install.sh | bash
set -e
DOMAIN="${DOMAIN:-148-135-209-79.sslip.io}"
DIR=/opt/qirolgraf
SRC=https://qirolshahar.github.io/server/grafserver.py

command -v python3 >/dev/null || { apt-get update -y && apt-get install -y python3; }
mkdir -p "$DIR/data"
curl -fsSL "$SRC?$(date +%s)" -o "$DIR/grafserver.py"

cat > /etc/systemd/system/qirolgraf.service <<EOF
[Unit]
Description=Qirol Shahar graffiti server
After=network.target

[Service]
ExecStart=/usr/bin/python3 $DIR/grafserver.py
WorkingDirectory=$DIR
Restart=always
RestartSec=2
User=root

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable qirolgraf >/dev/null 2>&1
systemctl restart qirolgraf
sleep 1
curl -fsS http://127.0.0.1:8787/health && echo "  <- graffiti server OK"

CF=/etc/caddy/Caddyfile
if [ -f "$CF" ] && command -v caddy >/dev/null; then
  if ! grep -q "$DOMAIN" "$CF"; then
    cp "$CF" "$CF.bak.qirol"
    printf '\n%s {\n\treverse_proxy 127.0.0.1:8787\n}\n' "$DOMAIN" >> "$CF"
    if caddy validate --config "$CF" --adapter caddyfile >/dev/null 2>&1; then
      systemctl reload caddy || caddy reload --config "$CF" --adapter caddyfile
      echo "Caddy: added https://$DOMAIN"
    else
      cp "$CF.bak.qirol" "$CF"
      echo "Caddy config check failed; Caddyfile left unchanged. Add this block by hand:"
      printf '%s {\n\treverse_proxy 127.0.0.1:8787\n}\n' "$DOMAIN"
    fi
  else
    echo "Caddy already has $DOMAIN"
  fi
else
  echo "Caddy (/etc/caddy/Caddyfile) not found. Point an HTTPS site for $DOMAIN to 127.0.0.1:8787."
fi
echo "Wait ~30 s for the certificate, then check: curl https://$DOMAIN/health"
