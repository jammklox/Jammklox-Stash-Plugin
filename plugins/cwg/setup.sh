#!/bin/bash
# CWG service - one-time setup (run as root):
#
#   sudo bash <stash config dir>/plugins/cwg/setup.sh
#
# Installs python3-venv if needed, creates the data folder /var/lib/cwg with the Python
# packages and the models that find outlines (about 450 MB) and installs the systemd unit
# cwg.service.
#
# Options:
#   --port N               service port (default 9994)
#   --user NAME            user the service runs as (default: owner of the plugin folder)
#   --stash-config PATH    Stash's config.yml (default: <plugin folder>/../../config.yml)
#   --stash-url URL        address of Stash as seen from this machine (default: found automatically)
#   --store DIR            folder for the large files (cutouts, films, small copies for mosaics), for example on
#                          a hard drive. What is there already moves along. Later runs remember it.
#   --uninstall            stop and remove the service (keeps /var/lib/cwg and the folder for the large files)
#   --purge                like --uninstall and also delete /var/lib/cwg and the large files: all designs and cutouts
set -euo pipefail

PLUGIN_DIR=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)
DATA=/var/lib/cwg
UNIT=/etc/systemd/system/cwg.service
PORT=9994
SERVICE_USER=""
STASH_CONFIG=""
STASH_URL=""
STORE=""
MODE=install

while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="$2"; shift 2 ;;
        --user) SERVICE_USER="$2"; shift 2 ;;
        --stash-config) STASH_CONFIG="$2"; shift 2 ;;
        --stash-url) STASH_URL="$2"; shift 2 ;;
        --store) STORE="${2%/}"; STORE=${STORE:-/}; shift 2 ;;
        --uninstall) MODE=uninstall; shift ;;
        --purge) MODE=purge; shift ;;
        -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1;36m[cwg]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[cwg] %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "please run with sudo: sudo bash $0"
command -v systemctl >/dev/null || die "systemd is required"

# Where the large files are now. A drop-in of the user counts more than the unit.
DROP=$(cat "$UNIT.d"/*.conf 2>/dev/null | sed -n 's/^Environment=CWG_STORE=//p' | tail -n 1 || true)
WAS=${DROP:-$(sed -n 's/^Environment=CWG_STORE=//p' "$UNIT" 2>/dev/null | tail -n 1 || true)}

if [ "$MODE" != install ]; then
    systemctl disable --now cwg.service 2>/dev/null || true
    rm -f "$UNIT"
    systemctl daemon-reload
    if [ "$MODE" = purge ]; then
        if [ -n "$WAS" ]; then
            rm -rf "$WAS/cuts" "$WAS/films" "$WAS/tiles.db" "$WAS/tiles.db-wal" "$WAS/tiles.db-shm"
            rmdir "$WAS" 2>/dev/null || true
        fi
        rm -rf "$DATA"
        say "deleted $DATA${WAS:+ and the large files in $WAS}"
    fi
    say "service removed. Pictures that you added to Stash stay there."
    if [ "$MODE" = uninstall ] && [ -n "$WAS" ]; then say "The large files stay in $WAS. To use them again later: setup.sh --store $WAS"; fi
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
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is needed"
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

STORE=${STORE:-$WAS}
case "$STORE" in
    ""|/?*) ;;
    *) die "--store needs a full path, for example /mnt/disk/cwg" ;;
esac
case "$STORE" in *[[:space:]\"\'\\%\$]*) die "--store: a path without spaces, quotes, % and \$ please" ;; esac
[ -z "$DROP" ] || [ "$DROP" = "$STORE" ] || die "a file in $UNIT.d says CWG_STORE=$DROP - please change it there"

say "plugin folder : $PLUGIN_DIR"
say "runs as       : $SERVICE_USER"
say "stash config  : $STASH_CONFIG"
say "stash address : $STASH_URL"
say "port          : $PORT"
[ -z "$STORE" ] || say "large files   : $STORE"

# ---------------------------------------------------------------- packages
NEED=""
python3 -c "import ensurepip, venv" 2>/dev/null || NEED="$NEED python3-venv"
ldconfig -p | grep -q 'libgomp\.so\.1' || NEED="$NEED libgomp1"
if [ -n "$NEED" ]; then
    say "installing$NEED"
    apt-get update -q
    # shellcheck disable=SC2086
    apt-get install -y -q $NEED
fi

install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0750 "$DATA"
FREE=$(df --output=avail -m "$DATA" | tail -n 1)
[ "$FREE" -gt 3000 ] || say "note: only $FREE MB free for $DATA. 1,000 stored cutouts need about 30 MB."
if [ -n "$STORE" ]; then
    install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0750 "$STORE"
    runuser -u "$SERVICE_USER" -- test -w "$STORE" -a -x "$STORE" || die "$SERVICE_USER may not write to $STORE"
    FROM=${WAS:-$DATA}
    if [ "$(readlink -f "$STORE")" != "$(readlink -f "$FROM")" ]; then
        systemctl stop cwg.service 2>/dev/null || true
        for x in cuts films tiles.db tiles.db-wal tiles.db-shm; do
            if [ -e "$FROM/$x" ] && [ ! -L "$FROM/$x" ]; then
                say "moving $FROM/$x to $STORE"
                cp -a "$FROM/$x" "$STORE/"
                rm -r "${FROM:?}/$x"
            fi
        done
    fi
fi
say "installing Python packages and models - this can take a few minutes"
runuser -u "$SERVICE_USER" -- env HOME="$DATA" CWG_DATA="$DATA" CWG_STORE="$STORE" CWG_STASH_CONFIG="$STASH_CONFIG" \
    sh "$PLUGIN_DIR/service/run.sh" --prepare

# --------------------------------------------------------------- systemd
# Group rights to read what the other two plugins of this list know, if they run as another user.
GROUPS_=""
for d in /var/lib/beta-safe /var/lib/tag-review; do
    if [ -d "$d" ]; then
        g=$(stat -c %G "$d")
        if [ "$g" != root ] && [ "$g" != "$SERVICE_GROUP" ]; then GROUPS_="$GROUPS_ $g"; fi
        runuser -u "$SERVICE_USER" -G "$SERVICE_GROUP" $(for x in $GROUPS_; do printf -- '-G %s ' "$x"; done) -- test -r "$d" -a -x "$d" || say "note: $SERVICE_USER may not read $d, so CWG cannot use what is stored there"
    fi
done
cat > "$UNIT" <<EOF
[Unit]
Description=CWG service for Stash, caption and wallpaper generator (port $PORT)
After=network-online.target
Wants=network-online.target
${STORE:+RequiresMountsFor=$STORE}

[Service]
Type=simple
User=$SERVICE_USER
Group=$SERVICE_GROUP
SupplementaryGroups=$GROUPS_
Environment=CWG_DATA=$DATA
${STORE:+Environment=CWG_STORE=$STORE}
Environment=CWG_PORT=$PORT
Environment=CWG_STASH_CONFIG=$STASH_CONFIG
Environment=CWG_STASH_URL=$STASH_URL
Environment=XDG_CACHE_HOME=$DATA/cache
ExecStart=/bin/sh "$PLUGIN_DIR/service/run.sh"
Restart=always
RestartSec=5
TimeoutStopSec=60
Nice=5
CPUWeight=40
IOWeight=40
# it may write into its own folders only
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$DATA $STORE

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable cwg.service >/dev/null 2>&1
systemctl restart cwg.service
for _ in $(seq 1 40); do
    sleep 1
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
        say "done. Open Stash and click CWG in the menu."
        say "note: if this machine has a firewall, open TCP port $PORT for the computers that use Stash."
        grep -q '^api_key:' "$STASH_CONFIG" || say "note: if Stash has a login, create an API key (Settings > Security). The service picks it up by itself."
        exit 0
    fi
done
systemctl status cwg.service --no-pager || true
die "the service did not start - see: journalctl -u cwg -n 50"
