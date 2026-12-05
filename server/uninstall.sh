#!/bin/bash
# Removes the Qirol Shahar graffiti server and its Caddy block. Saved art in /opt/qirolgraf/data is kept
# unless you run it with PURGE=1.
PORT=$(cat /opt/qirolgraf/port 2>/dev/null)
systemctl disable --now qirolgraf 2>/dev/null
systemctl disable --now qirolturn 2>/dev/null
rm -f /etc/systemd/system/qirolgraf.service /etc/systemd/system/qirolturn.service && systemctl daemon-reload
strip(){ awk 'BEGIN{skip=0} /^# qirolgraf begin/{skip=1} !skip{print} /^# qirolgraf end/{skip=0}' "$1.bak.qirol-remove" > /tmp/qirol.cf && cat /tmp/qirol.cf > "$1"; rm -f /tmp/qirol.cf; }
CF=/etc/caddy/Caddyfile
if [ -f "$CF" ] && grep -q "^# qirolgraf begin" "$CF"; then
  cp "$CF" "$CF.bak.qirol-remove"; strip "$CF"; systemctl reload caddy 2>/dev/null || true
elif command -v docker >/dev/null; then
  CCT=$(docker ps --format '{{.Names}} {{.Image}} {{.Ports}}' | awk '$2 ~ /caddy/ && /443->443/ {print $1; exit}')
  if [ -n "$CCT" ]; then
    H=$(docker inspect "$CCT" --format '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}')
    [ -z "$H" ] && H=$(docker inspect "$CCT" --format '{{range .Mounts}}{{if eq .Destination "/etc/caddy"}}{{.Source}}/Caddyfile{{end}}{{end}}')
    if [ -f "$H" ] && grep -q "^# qirolgraf begin" "$H"; then cp "$H" "$H.bak.qirol-remove"; strip "$H"; docker exec -i "$CCT" caddy reload --config /dev/stdin --adapter caddyfile < "$H" || true; fi
  fi
fi
if command -v ufw >/dev/null; then ufw status numbered | grep -E 'qirolgraf|qirolturn' | grep -o '^\[ *[0-9]*' | tr -d '[ ' | sort -rn | while read n; do yes | ufw delete "$n" >/dev/null; done; fi
[ "$PURGE" = "1" ] && rm -rf /opt/qirolgraf
echo "qirolgraf removed"
