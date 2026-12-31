#!/bin/bash
# Tag Review service - one-time setup (run as root):
#
#   sudo bash <stash config dir>/plugins/tag-review/setup.sh [--describe]
#
# Installs python3-venv if needed, creates the data folder /var/lib/tag-review with the
# Python packages and the models (about 2 GB) and installs the systemd unit tag-review.service.
#
# Options:
#   --describe             also install the model that writes descriptions (2 GB more)
#   --port N               service port (default 9996)
#   --user NAME            user the service runs as (default: owner of the plugin folder)
#   --stash-config PATH    Stash's config.yml (default: <plugin folder>/../../config.yml)
#   --stash-url URL        address of Stash as seen from this machine (default: found automatically)
#   --uninstall            stop and remove the service (keeps /var/lib/tag-review)
#   --purge                like --uninstall and also delete /var/lib/tag-review
set -euo pipefail

PLUGIN_DIR=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)
DATA=/var/lib/tag-review
UNIT=/etc/systemd/system/tag-review.service
PORT=9996
SERVICE_USER=""
STASH_CONFIG=""
STASH_URL=""
DESCRIBE=""
MODE=install

while [ $# -gt 0 ]; do
    case "$1" in
        --describe) DESCRIBE=--describe; shift ;;
        --port) PORT="$2"; shift 2 ;;
        --user) SERVICE_USER="$2"; shift 2 ;;
        --stash-config) STASH_CONFIG="$2"; shift 2 ;;
        --stash-url) STASH_URL="$2"; shift 2 ;;
        --uninstall) MODE=uninstall; shift ;;
        --purge) MODE=purge; shift ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1;36m[tag-review]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[tag-review] %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "please run with sudo: sudo bash $0"
command -v systemctl >/dev/null || die "systemd is required"

if [ "$MODE" != install ]; then
    systemctl disable --now tag-review.service 2>/dev/null || true
    rm -f "$UNIT"
    systemctl daemon-reload
    if [ "$MODE" = purge ]; then rm -rf "$DATA"; say "deleted $DATA"; fi
    say "service removed. Tags that you confirmed stay in Stash."
    exit 0
fi

# ---------------------------------------------------------------- detect
[ -n "$SERVICE_USER" ] || SERVICE_USER=$(stat -c %U "$PLUGIN_DIR")
[ "$SERVICE_USER" != root ] || die "the plugin folder belongs to root - pass --user <stash user>"
id "$SERVICE_USER" >/dev/null 2>&1 || die "user $SERVICE_USER does not exist"
SERVICE_GROUP=$(id -gn "$SERVICE_USER")

if [ -z "$STASH_CONFIG" ]; then
    for c in "$PLUGIN_DIR/../../config.yml" "$(getent passwd "$SERVICE_USER" | cut -d: -f6)/.stash/config.yml"; do
        if [ -f "$c" ]; then STASH_CONFIG=$(readlink -f "$c"); break; fi
    done
fi
[ -n "$STASH_CONFIG" ] && [ -f "$STASH_CONFIG" ] || die "Stash's config.yml not found - pass --stash-config PATH"

answers() { python3 - "$1" <<'PY'
import ssl, sys, urllib.request
c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE
try:
    urllib.request.urlopen(sys.argv[1] + "/healthz", timeout=4, context=c)
except Exception:
    sys.exit(1)
PY
}
command -v python3 >/dev/null || { say "installing python3"; apt-get update -q; apt-get install -y -q python3; }
if [ -z "$STASH_URL" ]; then
    P=$(sed -n 's/^port:[[:space:]]*["'\'']\{0,1\}\([0-9]\{1,\}\).*/\1/p' "$STASH_CONFIG" | head -n 1)
    for h in 127.0.0.1 $(hostname -I 2>/dev/null); do          # Stash in Docker may listen on one address only
        case "$h" in *:*) h="[$h]" ;; esac
        for s in http https; do
            if answers "$s://$h:${P:-9999}"; then STASH_URL="$s://$h:${P:-9999}"; break 2; fi
        done
    done
    [ -n "$STASH_URL" ] || die "Stash does not answer on port ${P:-9999} - start Stash or pass --stash-url http://<address>:<port>"
fi

say "plugin folder : $PLUGIN_DIR"
say "runs as       : $SERVICE_USER"
say "stash config  : $STASH_CONFIG"
say "stash address : $STASH_URL"
say "port          : $PORT"

# ---------------------------------------------------------------- packages
NEED=""
python3 -c "import ensurepip, venv" 2>/dev/null || NEED="$NEED python3-venv"
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || NEED="$NEED ffmpeg"      # only for the funscripts
ldconfig -p | grep -q 'libgomp\.so\.1' || NEED="$NEED libgomp1"
GROUPS_=""
if ls /dev/dri/renderD* >/dev/null 2>&1; then                  # a graphics card makes scanning several times faster
    ldconfig -p | grep -q 'libvulkan\.so\.1' || NEED="$NEED libvulkan1"
    ls /usr/share/vulkan/icd.d/*.json >/dev/null 2>&1 || NEED="$NEED mesa-vulkan-drivers"
    for g in render video; do if getent group "$g" >/dev/null; then GROUPS_="$GROUPS_ $g"; fi; done
fi
if [ -n "$NEED" ]; then
    say "installing$NEED"
    apt-get update -q
    # shellcheck disable=SC2086
    apt-get install -y -q $NEED
fi

install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0750 "$DATA"
FREE=$(df --output=avail -m "$DATA" | tail -n 1)
[ "$FREE" -gt 8000 ] || say "note: only $FREE MB free for $DATA. A large library needs about 1.7 GB per 500,000 pictures and video frames."
say "installing Python packages and models - this can take a while"
runuser -u "$SERVICE_USER" -- env HOME="$DATA" TAG_REVIEW_DATA="$DATA" TAG_REVIEW_STASH_CONFIG="$STASH_CONFIG" \
    sh "$PLUGIN_DIR/service/run.sh" --prepare $DESCRIBE

# --------------------------------------------------------------- systemd
cat > "$UNIT" <<EOF
[Unit]
Description=Tag Review service for Stash (port $PORT)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_GROUP
SupplementaryGroups=$GROUPS_
Environment=TAG_REVIEW_DATA=$DATA
Environment=TAG_REVIEW_PORT=$PORT
Environment=TAG_REVIEW_STASH_CONFIG=$STASH_CONFIG
Environment=TAG_REVIEW_STASH_URL=$STASH_URL
Environment=XDG_CACHE_HOME=$DATA/cache
ExecStart=/bin/sh "$PLUGIN_DIR/service/run.sh"
Restart=always
RestartSec=5
TimeoutStopSec=90
Nice=5
CPUWeight=40
IOWeight=40
# it may write into its own folder only
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$DATA

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable tag-review.service >/dev/null 2>&1
systemctl restart tag-review.service
for _ in $(seq 1 40); do
    sleep 1
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
        say "done. Open Stash and click Tag Review in the menu."
        say "note: if this machine has a firewall, open TCP port $PORT for the computers that use Stash."
        grep -q '^api_key:' "$STASH_CONFIG" || say "note: if Stash has a login, create an API key (Settings > Security). The service picks it up by itself."
        exit 0
    fi
done
systemctl status tag-review.service --no-pager || true
die "the service did not start - see: journalctl -u tag-review -n 50"
