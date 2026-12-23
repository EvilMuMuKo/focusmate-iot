#!/usr/bin/env bash
# FocusMate cloud relay — one-shot deployment over the hotspot window.
# Everything rides 443/HTTPS because the user's daily network filters
# non-standard outbound ports.
set -euo pipefail
HOST=124.71.203.159
SSH="ssh -o ConnectTimeout=8 -o ServerAliveInterval=5 root@$HOST"
SCP="scp -o ConnectTimeout=8"
DOMAIN="124.71.203.159.sslip.io"
TOKEN="$(cat /tmp/fm_relay_token.txt)"
DEST=/opt/focusmate-relay

echo "== 1/7 packages =="
$SSH "export DEBIAN_FRONTEND=noninteractive; apt-get install -y -q python3.12-venv certbot >/dev/null 2>&1; echo pkgs-done"

echo "== 2/7 upload =="
$SSH "mkdir -p $DEST/certs"
$SCP cloud_relay.py requirements.txt root@$HOST:$DEST/ >/dev/null
$SSH "cd $DEST && rm -rf venv && python3 -m venv venv && ./venv/bin/pip install -q -i https://mirrors.huaweicloud.com/repository/pypi/simple -r requirements.txt 2>&1 | tail -1; ./venv/bin/python -c 'import fastapi,paho.mqtt.client; print(\"deps-ok\")' 2>/dev/null || ./venv/bin/python -c 'import paho.mqtt.client; print(\"deps-ok-minimal\")'"

echo "== 3/7 relay config =="
MQTT_USER=$(python3 -c "import json;print(json.load(open('../config.local.json'))['mqtt']['username'])")
MQTT_PASS=$(python3 -c "import json;print(json.load(open('../config.local.json'))['mqtt']['password'])")
$SSH "cat > $DEST/relay_config.json" <<JSON
{
  "mqtt": {"host": "127.0.0.1", "port": 1883, "username": "$MQTT_USER", "password": "$MQTT_PASS"},
  "relay_token": "$TOKEN"
}
JSON
echo config-written

echo "== 4/7 security group probe (80/443) =="
$SSH "pkill -f 'http.server 8' 2>/dev/null; (nohup python3 -m http.server 80 >/dev/null 2>&1 &); (nohup python3 -m http.server 443 --directory /tmp >/dev/null 2>&1 &); sleep 1; echo listeners-up" 2>/dev/null || true
sleep 2
P80=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://$HOST/" 2>/dev/null || echo 000)
P443=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://$HOST:443/" 2>/dev/null || echo 000)
$SSH "pkill -f 'http.server' 2>/dev/null; echo probe-cleaned" 2>/dev/null || true
echo "port80=$P80 port443=$P443"

echo "== 5/7 TLS certificate =="
if [ "$P80" = "200" ] || [ "$P80" = "404" ]; then
  CHALLENGE="http"
elif [ "$P443" = "200" ] || [ "$P443" = "404" ]; then
  CHALLENGE="tls-alpn"
else
  echo "BLOCKED: neither 80 nor 443 reachable from outside — security group must be opened"
  echo "80 result: $P80 / 443 result: $P443"
  exit 2
fi
echo "challenge: $CHALLENGE"
if [ "$CHALLENGE" = "http" ]; then
  $SSH "certbot certonly --standalone -d $DOMAIN --non-interactive --agree-tos --register-unsafely-without-email --preferred-challenges http 2>&1 | tail -2"
else
  $SSH "certbot certonly --standalone -d $DOMAIN --non-interactive --agree-tos --register-unsafely-without-email --preferred-challenges tls-alpn-01 2>&1 | tail -2"
fi

echo "== 6/7 relay service on 443 =="
$SSH "cat > /etc/systemd/system/focusmate-relay.service" <<UNIT
[Unit]
Description=FocusMate cloud relay (HTTPS read-only API + web push)
After=network.target docker.service
Wants=network.target

[Service]
Type=simple
User=root
WorkingDirectory=$DEST
ExecStart=$DEST/venv/bin/python $DEST/cloud_relay.py --port 443 --cert /etc/letsencrypt/live/$DOMAIN/fullchain.pem --key /etc/letsencrypt/live/$DOMAIN/privkey.pem
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT
$SSH "systemctl daemon-reload && systemctl enable focusmate-relay >/dev/null 2>&1; systemctl restart focusmate-relay; sleep 3; systemctl is-active focusmate-relay; journalctl -u focusmate-relay --no-pager -n 5 2>/dev/null | tail -3"

echo "== 7/7 end-to-end API check =="
curl -s --max-time 8 "https://$DOMAIN/api/health" | head -c 200; echo
curl -s --max-time 8 "https://$DOMAIN/api/state?token=$TOKEN" | head -c 150; echo
echo "DEPLOY-COMPLETE"
