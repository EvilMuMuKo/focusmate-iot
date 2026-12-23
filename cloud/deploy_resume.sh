#!/usr/bin/env bash
# resume from step 4 — packages/upload/config already done in the first pass
set -euo pipefail
HOST=124.71.203.159
SSH="ssh -o ConnectTimeout=8 -o ServerAliveInterval=5 root@$HOST"
DOMAIN="124.71.203.159.sslip.io"
TOKEN="$(cat /tmp/fm_relay_token.txt)"
DEST=/opt/focusmate-relay

echo "== security group probe (80/443) =="
$SSH "pkill -f 'http.server' 2>/dev/null; (nohup python3 -m http.server 80 --directory /tmp >/dev/null 2>&1 &); (nohup python3 -m http.server 443 --directory /tmp >/dev/null 2>&1 &); sleep 1; echo listeners-up" 2>/dev/null || true
sleep 2
P80=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://$HOST/" 2>/dev/null || echo 000)
P443=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://$HOST:443/" 2>/dev/null || echo 000)
$SSH "pkill -f 'http.server' 2>/dev/null; echo probe-cleaned" 2>/dev/null || true
echo "port80=[$P80] port443=[$P443]"

CHALLENGE=""
case "$P80" in 200|404|403|301) CHALLENGE="http";; esac
if [ -z "$CHALLENGE" ]; then
  case "$P443" in 200|404|403|301) CHALLENGE="tls-alpn";; esac
fi
if [ -z "$CHALLENGE" ]; then
  echo "STILL-BLOCKED: 80=[$P80] 443=[$P443] — security group rule not effective yet"
  exit 2
fi

echo "== TLS certificate via $CHALLENGE =="
if [ "$CHALLENGE" = "http" ]; then
  $SSH "certbot certonly --standalone -d $DOMAIN --non-interactive --agree-tos --register-unsafely-without-email --preferred-challenges http 2>&1 | tail -3"
else
  $SSH "certbot certonly --standalone -d $DOMAIN --non-interactive --agree-tos --register-unsafely-without-email --preferred-challenges tls-alpn-01 2>&1 | tail -3"
fi

echo "== relay service on 443 =="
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
$SSH "systemctl daemon-reload && systemctl enable focusmate-relay >/dev/null 2>&1; systemctl restart focusmate-relay; sleep 3; systemctl is-active focusmate-relay"

echo "== end-to-end API check =="
curl -s --max-time 8 "https://$DOMAIN/api/health"; echo
echo "RESUME-COMPLETE"
