#!/bin/bash
# Removes the Qirol Shahar graffiti server and its Caddy block. Saved art in /opt/qirolgraf/data is kept
# unless you run it with PURGE=1.
systemctl disable --now qirolgraf 2>/dev/null
rm -f /etc/systemd/system/qirolgraf.service && systemctl daemon-reload
CF=/etc/caddy/Caddyfile
if [ -f "$CF" ] && grep -q "^# qirolgraf begin" "$CF"; then
  cp "$CF" "$CF.bak.qirol-remove"
  awk 'BEGIN{skip=0} /^# qirolgraf begin/{skip=1} !skip{print} /^# qirolgraf end/{skip=0}' "$CF.bak.qirol-remove" > "$CF"
  systemctl reload caddy 2>/dev/null || true
fi
[ "$PURGE" = "1" ] && rm -rf /opt/qirolgraf
echo "qirolgraf removed"
