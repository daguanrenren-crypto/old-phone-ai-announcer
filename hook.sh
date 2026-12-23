#!/bin/bash
# Non-blocking lifecycle hook for AI agents / local scripts
# Usage: ./hook.sh <Seat> <start|done|decision|alert> "<Message>" [Title] [normal|urgent]
set -euo pipefail

SOURCE="${1:-Agent}"
EVENT="${2:-done}"
TEXT="${3:-}"
TITLE="${4:-}"
PRIORITY="${5:-normal}"
PORT="${ANNOUNCE_PORT:-8788}"

[ -z "$TEXT" ] && exit 0

python3 - "$SOURCE" "$EVENT" "$TEXT" "$TITLE" "$PRIORITY" "$PORT" <<'PY' >/dev/null 2>&1 &
import json, sys, urllib.request
source, event, text, title, priority, port = sys.argv[1:7]
payload = json.dumps({
    "source": source,
    "event": event,
    "title": title,
    "text": text,
    "priority": priority,
}, ensure_ascii=False).encode("utf-8")
req = urllib.request.Request(
    f"http://127.0.0.1:{port}/api/announce",
    data=payload,
    headers={"Content-Type": "application/json"},
    method="POST",
)
try:
    urllib.request.urlopen(req, timeout=3)
except Exception:
    pass
PY
