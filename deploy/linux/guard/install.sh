#!/bin/bash
# Install or update the failsafes on neo's server. Run as root; it does not restart neo. Limits suit a 62 GB server.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Run with sudo"; exit 1; }
managed=/etc/claude-code/managed-settings.json
# Check everything first: an update must not stop halfway.
if [ -e $managed ] && ! python3 -I - $managed <<'PY'
import json, sys
data = json.load(open(sys.argv[1]))
ours = all("neo-notice-hook" in hook["command"] for groups in data.get("hooks", {}).values() for g in groups for hook in g["hooks"])
sys.exit(0 if ours and set(data) <= {"hooks"} else 1)
PY
then echo "$managed has other settings: merge managed-settings.json into it by hand"; exit 1; fi
LIMITS="neo:38G neo-herdr:10G"
for pair in $LIMITS; do
  used=$(systemctl show "${pair%:*}" -p MemoryCurrent --value)
  if [[ $used =~ ^[0-9]{1,15}$ ]] && [ "$used" -ge "$(numfmt --from=iec "${pair#*:}")" ]; then
    echo "${pair%:*} already uses more than ${pair#*:}: the limit would kill a run now. Try again later."; exit 1
  fi
done
for pair in $LIMITS; do
  unit=${pair%:*}; dir=/etc/systemd/system/$unit.service.d
  install -d -m 755 "$dir"
  sed -e "s/__HERE__/$unit/" -e "s/__MAX__/${pair#*:}/" memory.conf > "$dir/50-memory.conf"
done
if ! command -v earlyoom >/dev/null; then
  DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y --no-install-recommends earlyoom
fi
if [ -e /etc/default/earlyoom ] && ! grep -q "neo guard" /etc/default/earlyoom; then [ -e /etc/default/earlyoom.orig ] || cp /etc/default/earlyoom /etc/default/earlyoom.orig; fi
echo "# Written by the neo guard installer; the original is earlyoom.orig" > /etc/default/earlyoom
echo "EARLYOOM_ARGS=\"-m 6,3 -r 3600 --avoid '^(systemd.*|sshd|tailscaled|herdr|python)\$'\"" >> /etc/default/earlyoom
install -m 755 neo_guard.py /usr/local/sbin/neo-guard
install -m 755 neo_notice_hook.py /usr/local/bin/neo-notice-hook
install -d -m 755 /etc/claude-code
install -m 644 managed-settings.json $managed
install -m 644 neo-guard.service neo-softdog.service /etc/systemd/system/
install -d -m 755 /etc/systemd/system.conf.d
install -m 644 watchdog.conf /etc/systemd/system.conf.d/50-neo-watchdog.conf
systemctl daemon-reload
systemctl enable -q earlyoom neo-softdog neo-guard
systemctl restart earlyoom neo-softdog neo-guard
