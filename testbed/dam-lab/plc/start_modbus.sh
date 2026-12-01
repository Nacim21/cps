#!/bin/sh
set -eu
# OpenPLC v3 interactive command channel binds 127.0.0.1:43628.
# This helper runs inside the PLC container and never exposes that socket.
#
# At cold boot the command channel can answer "OK" to start_modbus(15020)
# a moment before the Modbus server actually binds the port; a helper that
# trusts that first "OK" and exits leaves the server down (observed on the
# spillway role). So we re-issue the command and only declare success once
# the port is genuinely LISTENing, retrying for up to ~60s.
PORT=15020
HEXPORT=3AAC   # 15020 in the uppercase hex /proc/net/tcp uses

is_listening() {
  # field 2 = local addr "IP:PORT" (hex), field 4 = state (0A == LISTEN)
  awk '{print $2, $4}' /proc/net/tcp 2>/dev/null | grep -qi ":${HEXPORT} 0A"
}

send_start() {
  bash -c 'exec 3<>/dev/tcp/127.0.0.1/43628; printf "start_modbus('"$PORT"')\n" >&3; IFS= read -r line <&3; printf "%s" "$line"' 2>/dev/null
}

attempt=0
while [ "$attempt" -lt 240 ]; do
  attempt=$((attempt + 1))
  if is_listening; then
    echo '{"component":"OPENPLC","event":"modbus_server_started","port":15020}'
    exit 0
  fi
  send_start >/dev/null 2>&1 || true
  sleep 0.25
done

if is_listening; then
  echo '{"component":"OPENPLC","event":"modbus_server_started","port":15020}'
  exit 0
fi
echo '{"component":"OPENPLC","event":"modbus_server_failed","port":15020}' >&2
exit 1
