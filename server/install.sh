#!/bin/bash
# Qirol Shahar graffiti server: installs an isolated service and adds one HTTPS site to Caddy.
# Run on the server as root:  curl -fsSL https://qirolshahar.github.io/server/install.sh | bash
#
# What it touches (and nothing else):
#   /opt/qirolgraf/                     the program and its data
#   /etc/systemd/system/qirolgraf.service
#   /etc/systemd/system/qirolturn.service + the coturn package (TURN relay, ports 3478 and 49160-49200/udp)
#   /etc/caddy/Caddyfile                one site block appended (backup kept as Caddyfile.bak.qirol)
#   (or, when Caddy runs in Docker: that container's mounted Caddyfile, reloaded inside the container)
# The service runs as its own unprivileged user, listens only on 127.0.0.1 (or the Docker network gateway), can write only to its data folder,
# and is limited to 300 MB of memory and half a CPU core, so it cannot slow down or harm your other apps.
set -e
BIND=127.0.0.1
DOMAIN="${DOMAIN:-148-135-209-79.sslip.io}"
DIR=/opt/qirolgraf
SRC=https://qirolshahar.github.io/server/grafserver.py

command -v python3 >/dev/null || { apt-get update -y && apt-get install -y python3; }

# Caddy running inside Docker (e.g. a compose project): it reaches us through its network's gateway address
CCT=""
if [ ! -f /etc/caddy/Caddyfile ] && command -v docker >/dev/null; then
  CCT=$(docker ps --format '{{.Names}} {{.Image}} {{.Ports}}' | awk '$2 ~ /caddy/ && /443->443/ {print $1; exit}')
  if [ -n "$CCT" ]; then
    NET=$(docker inspect "$CCT" --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{"\n"}}{{end}}' | head -1)
    BIND=$(docker network inspect "$NET" --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')
    SUBNET=$(docker network inspect "$NET" --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')
    HOSTCF=$(docker inspect "$CCT" --format '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}')
    [ -z "$HOSTCF" ] && HOSTCF=$(docker inspect "$CCT" --format '{{range .Mounts}}{{if eq .Destination "/etc/caddy"}}{{.Source}}/Caddyfile{{end}}{{end}}')
    echo "Caddy in Docker: $CCT (network $NET, gateway $BIND, file $HOSTCF)"
    [ -z "$BIND" ] && { echo "Could not read the Docker network gateway"; exit 1; }
  fi
fi

# pick a free local port (8787 unless something else already uses it); keep the one chosen before
PORT=""
[ -f "$DIR/port" ] && PORT=$(cat "$DIR/port")
port_busy(){ (ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | awk '{print $4}' | grep -qE "[:.]$1\$"; }
if [ -z "$PORT" ]; then
  PORT=8787
  while port_busy "$PORT"; do PORT=$((PORT+1)); done
fi

mkdir -p "$DIR/data"
curl -fsSL "$SRC?$(date +%s)" -o "$DIR/grafserver.py"
echo "$PORT" > "$DIR/port"
id qirolgraf >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin qirolgraf
chown -R qirolgraf:qirolgraf "$DIR/data"

# TURN relay (coturn) for players whose phone network blocks direct links. Its own service, own ports, capped bandwidth.
# Skipped when coturn is already running on this server for something else, or with NO_TURN=1.
PUBIP="${PUBIP:-$(echo "$DOMAIN" | sed -n 's/^\([0-9]*\)-\([0-9]*\)-\([0-9]*\)-\([0-9]*\)\..*/\1.\2.\3.\4/p')}"
TURN_HOST=""
if [ "${NO_TURN:-0}" != 1 ] && [ -n "$PUBIP" ]; then
  if systemctl is-active --quiet coturn 2>/dev/null; then
    echo "coturn is already running here for something else: TURN relay skipped (your coturn is untouched)"
  else
    if ! command -v turnserver >/dev/null; then
      apt-get update -y >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y coturn >/dev/null
      # the package's own service is not ours: keep it off so it never takes the port
      systemctl disable --now coturn >/dev/null 2>&1 || true
    fi
    if command -v turnserver >/dev/null; then
      [ -s "$DIR/turn_secret" ] || head -c 48 /dev/urandom | base64 | tr -dc A-Za-z0-9 | head -c 40 > "$DIR/turn_secret"
      chown root:qirolgraf "$DIR/turn_secret"; chmod 640 "$DIR/turn_secret"
      cat > "$DIR/turnserver.conf" <<TURNCONF
listening-port=3478
listening-ip=$PUBIP
relay-ip=$PUBIP
external-ip=$PUBIP
min-port=49160
max-port=49200
fingerprint
use-auth-secret
static-auth-secret=$(cat "$DIR/turn_secret")
realm=qirolshahar
no-tls
no-dtls
no-cli
no-multicast-peers
no-software-attribute
total-quota=120
max-bps=96000
bps-capacity=3000000
stale-nonce=600
userdb=$DIR/data/turndb
pidfile=/run/qirolturn/turn.pid
log-file=stdout
simple-log
denied-peer-ip=0.0.0.0-0.255.255.255
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=100.64.0.0-100.127.255.255
denied-peer-ip=127.0.0.0-127.255.255.255
denied-peer-ip=169.254.0.0-169.254.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.168.0.0-192.168.255.255
denied-peer-ip=$PUBIP-$PUBIP
TURNCONF
      chown root:qirolgraf "$DIR/turnserver.conf"; chmod 640 "$DIR/turnserver.conf"
      cat > /etc/systemd/system/qirolturn.service <<TURNUNIT
[Unit]
Description=Qirol Shahar TURN relay
After=network-online.target
StartLimitIntervalSec=0

[Service]
ExecStart=$(command -v turnserver) -c $DIR/turnserver.conf
User=qirolgraf
Group=qirolgraf
RuntimeDirectory=qirolturn
Restart=always
RestartSec=3
MemoryMax=150M
CPUQuota=40%
Nice=10
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DIR/data

[Install]
WantedBy=multi-user.target
TURNUNIT
      systemctl daemon-reload
      systemctl enable qirolturn >/dev/null 2>&1
      systemctl restart qirolturn
      if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
        ufw allow 3478/udp comment qirolturn >/dev/null; ufw allow 3478/tcp comment qirolturn >/dev/null; ufw allow 49160:49200/udp comment qirolturn >/dev/null
        echo "ufw: opened 3478 (udp+tcp) and 49160-49200/udp for the TURN relay"
      fi
      sleep 1
      if systemctl is-active --quiet qirolturn; then TURN_HOST="$PUBIP"; echo "TURN relay OK on $PUBIP:3478"
      else echo "Warning: TURN relay did not start (journalctl -u qirolturn -n 20); the game still works without it"; fi
    fi
  fi
fi

cat > /etc/systemd/system/qirolgraf.service <<EOF
[Unit]
Description=Qirol Shahar graffiti server
After=network.target docker.service
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/python3 $DIR/grafserver.py
WorkingDirectory=$DIR
Environment=PORT=$PORT
Environment=HOST=$BIND
Environment=TURN_HOST=$TURN_HOST
Environment=TURN_SECRET_FILE=$DIR/turn_secret
User=qirolgraf
Group=qirolgraf
Restart=always
RestartSec=3
# isolation and limits (it also carries the game signalling: one light thread per online player)
TasksMax=4000
MemoryMax=300M
CPUQuota=50%
Nice=10
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$DIR/data

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable qirolgraf >/dev/null 2>&1
systemctl restart qirolgraf
sleep 2
curl -fsS "http://$BIND:$PORT/health" && echo "  <- graffiti server OK on $BIND:$PORT" || echo "Warning: the service did not answer yet (check: journalctl -u qirolgraf -n 20)"

CF=/etc/caddy/Caddyfile
if [ -n "$CCT" ]; then
  # the firewall must let the Caddy container reach us (only from that Docker network)
  if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then ufw allow from "$SUBNET" to any port "$PORT" proto tcp comment qirolgraf >/dev/null && echo "ufw: allowed $SUBNET -> $PORT"; fi
  if [ -z "$HOSTCF" ] || [ ! -f "$HOSTCF" ]; then
    echo "Could not find the Caddyfile of $CCT on the host. Add this block to it by hand and reload Caddy:"
    printf '%s {\n\treverse_proxy %s:%s\n}\n' "$DOMAIN" "$BIND" "$PORT"
  else
    cp "$HOSTCF" "$HOSTCF.bak.qirol"
    awk 'BEGIN{skip=0} /^# qirolgraf begin/{skip=1} !skip{print} /^# qirolgraf end/{skip=0}' "$HOSTCF.bak.qirol" > /tmp/qirol.cf
    printf '\n# qirolgraf begin (Qirol Shahar graffiti server)\n%s {\n\treverse_proxy %s:%s\n}\n# qirolgraf end\n' "$DOMAIN" "$BIND" "$PORT" >> /tmp/qirol.cf
    # write in place, then feed the file to the container's Caddy over stdin (a deploy that replaced the file
    # leaves the container looking at the old copy); an invalid config is refused and the old one keeps running
    cat /tmp/qirol.cf > "$HOSTCF"; rm -f /tmp/qirol.cf
    if docker exec -i "$CCT" caddy reload --config /dev/stdin --adapter caddyfile < "$HOSTCF"; then
      echo "Caddy ($CCT): https://$DOMAIN -> $BIND:$PORT (your other sites are unchanged)"
    else
      cat "$HOSTCF.bak.qirol" > "$HOSTCF"
      echo "Caddy refused the new config; the Caddyfile was restored and your sites keep running as before."
    fi
  fi
elif [ -f "$CF" ] && command -v caddy >/dev/null; then
  cp "$CF" "$CF.bak.qirol"
  # remove an older block of ours, then add the current one
  awk -v d="$DOMAIN" 'BEGIN{skip=0} $0 ~ "^# qirolgraf begin"{skip=1} !skip{print} $0 ~ "^# qirolgraf end"{skip=0}' "$CF.bak.qirol" | \
    awk -v d="$DOMAIN" 'BEGIN{skip=0} $1==d && $2=="{"{skip=1} !skip{print} skip && $0 ~ /^}/{skip=0}' > "$CF.new"
  printf '\n# qirolgraf begin (Qirol Shahar graffiti server)\n%s {\n\treverse_proxy 127.0.0.1:%s\n}\n# qirolgraf end\n' "$DOMAIN" "$PORT" >> "$CF.new"
  if caddy validate --config "$CF.new" --adapter caddyfile >/dev/null 2>&1; then
    mv "$CF.new" "$CF"
    systemctl reload caddy 2>/dev/null || caddy reload --config "$CF" --adapter caddyfile
    echo "Caddy: https://$DOMAIN -> 127.0.0.1:$PORT (your other sites are unchanged)"
  else
    rm -f "$CF.new"
    echo "Caddy config check failed; Caddyfile left unchanged. Add this block by hand:"
    printf '%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$DOMAIN" "$PORT"
  fi
else
  echo "Caddy (/etc/caddy/Caddyfile) not found. Point an HTTPS site for $DOMAIN to 127.0.0.1:$PORT."
fi
echo "Wait ~30 s for the certificate, then check: curl https://$DOMAIN/health"
echo "Remove everything later with:  curl -fsSL https://qirolshahar.github.io/server/uninstall.sh | bash"
