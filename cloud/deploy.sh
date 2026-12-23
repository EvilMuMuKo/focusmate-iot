#!/usr/bin/env bash
# FocusMate cloud relay deployment — run locally, targets the Huawei ECS.
# usage: RELAY_HOST=124.71.203.159 SSH_USER=root ./deploy.sh
set -euo pipefail
HOST="${RELAY_HOST:-124.71.203.159}"
USER_="${SSH_USER:-root}"
DEST=/opt/focusmate-relay
echo "== uploading relay =="
ssh -o ConnectTimeout=8 "$USER_@$HOST" "mkdir -p $DEST/certs"
scp -o ConnectTimeout=8 cloud_relay.py requirements.txt "$USER_@$HOST:$DEST/"
echo "== installing deps =="
ssh "$USER_@$HOST" "cd $DEST && (python3 -m venv venv 2>/dev/null || true) && ./venv/bin/pip install -q -r requirements.txt && echo deps-ok"
echo "== relay config =="
if ssh "$USER_@$HOST" "test -f $DEST/relay_config.json"; then
  echo "config exists, keeping"
else
  echo "creating config — EDIT relay_config.json on server if MQTT creds differ"
  ssh "$USER_@$HOST" "cat > $DEST/relay_config.json" <<JSON
{
  "mqtt": {"host": "127.0.0.1", "port": 1883, "username": "", "password": ""},
  "relay_token": "$(cat /tmp/fm_relay_token.txt 2>/dev/null || echo CHANGE_ME)"
}
JSON
fi
echo "== systemd =="
scp focusmate-relay.service "$USER_@$HOST:/etc/systemd/system/"
ssh "$USER_@$HOST" "systemctl daemon-reload && systemctl enable focusmate-relay || true"
echo "deploy script stage-1 done — TLS certificate step runs separately"
