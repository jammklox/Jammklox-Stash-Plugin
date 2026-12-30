#!/bin/sh
# Started by systemd (tag-review.service). Keeps the venv in step with requirements.txt, then runs the service.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DATA=${TAG_REVIEW_DATA:-/var/lib/tag-review}
VENV="$DATA/venv"
SUM=$(sha256sum "$HERE/requirements.txt" | cut -d' ' -f1)
if [ "$(cat "$VENV/.req-sha" 2>/dev/null)" != "$SUM" ]; then
    echo "tag-review: installing Python packages into $VENV"
    [ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --disable-pip-version-check --no-cache-dir -q --retries 10 --timeout 60 -r "$HERE/requirements.txt"
    echo "$SUM" > "$VENV/.req-sha"
fi
export PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1 ORT_DISABLE_TELEMETRY=1
exec "$VENV/bin/python" -m tagreview "$@"
