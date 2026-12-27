#!/usr/bin/env bash
# Installs the Stack Hub host collector (SMART, containers, backups, failed services, restart needed).
#
#   sudo bash install.sh [--data DIR] [--backup NAME=PATH[=MAX_DAYS]]... [--ntfy URL] [--lang en|de] [--ignore CONTAINER]...
#   sudo bash install.sh --uninstall
#
#   --data    Stack Hub's data folder as seen from the host
#             (default: ../../../plugin_data/stack-hub next to Stash's plugins folder)
#   --backup  folder, file or glob; its newest file is the date of the backup (default 8 days)
#   --ntfy    push new problems to this ntfy topic, e.g. https://ntfy.example/my-topic
# Run it again to change the options. The settings are kept in /etc/stack-hub.json.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)

if [ "${1:-}" = "--uninstall" ]; then
    systemctl disable --now stack-hub.timer 2>/dev/null || true
    rm -f /etc/systemd/system/stack-hub.service /etc/systemd/system/stack-hub.timer /etc/stack-hub.json
    rm -rf /usr/local/lib/stack-hub /var/lib/stack-hub
    systemctl daemon-reload
    echo "removed"; exit 0
fi

data=""; ntfy=""; lang=en; backups=(); ignore=()
while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || { echo "$1 needs a value"; exit 1; }
    case "$1" in
        --data) data=$2 ;; --ntfy) ntfy=$2 ;; --lang) lang=$2 ;;
        --backup) backups+=("$2") ;; --ignore) ignore+=("$2") ;;
        *) echo "unknown option $1"; exit 1 ;;
    esac
    shift 2
done
[ -n "$data" ] || data=$(readlink -m "$here/../../../plugin_data/stack-hub")
parent=$(dirname "$data")
while [ ! -d "$parent" ]; do parent=$(dirname "$parent"); done
uid=$(stat -c %u "$parent"); gid=$(stat -c %g "$parent")
[ "$uid" -ne 0 ] || echo "note: $parent belongs to root"
# with the rights of the folder's owner, never root's
setpriv --reuid "$uid" --regid "$gid" --clear-groups mkdir -p "$data"

# A root-owned copy: a plugin update must not change what runs as root.
install -d -m 755 /usr/local/lib/stack-hub
install -m 755 "$here/collector.py" /usr/local/lib/stack-hub/collector.py
( umask 077; python3 - "$data/host.json" "$uid" "$gid" "$ntfy" "$lang" "${#backups[@]}" "${backups[@]}" "${ignore[@]}" > /etc/stack-hub.json <<'PY'
import json, sys
out, uid, gid, ntfy, lang, n = sys.argv[1:7]
rest = sys.argv[7:]
backups = []
for spec in rest[:int(n)]:
    name, path, *days = spec.split("=")
    backups.append({"name": name, "path": path, "max_days": float(days[0]) if days else 8})
print(json.dumps({"output": out, "uid": int(uid), "gid": int(gid), "ntfy": ntfy, "language": lang,
                  "backups": backups, "ignore_containers": rest[int(n):]}, indent=1))
PY
)
chmod 600 /etc/stack-hub.json

cat > /etc/systemd/system/stack-hub.service <<'UNIT'
[Unit]
Description=Collect host state for Stack Hub
After=docker.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/lib/stack-hub/collector.py
Nice=10
NoNewPrivileges=yes
PrivateTmp=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
UNIT
cat > /etc/systemd/system/stack-hub.timer <<'UNIT'
[Unit]
Description=Collect host state for Stack Hub every 15 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=15min

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl start stack-hub.service
systemctl enable --now stack-hub.timer
journalctl -u stack-hub.service -n 1 --no-pager -o cat
command -v smartctl >/dev/null || echo "hint: install smartmontools for the disk health"
echo "done: $data/host.json"
