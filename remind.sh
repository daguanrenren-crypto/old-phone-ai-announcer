#!/bin/bash
# Scheduled voice reminder helper
# Usage 1 (minutes): ./remind.sh 30 "Muse" "Time to stretch and drink some water."
# Usage 2 (HH:MM)  : ./remind.sh 22:55 "Agent" "Time for your evening workout!" urgent
set -euo pipefail

WHEN="${1:-5}"
SOURCE="${2:-Agent}"
TEXT="${3:-Time to take a quick break.}"
PRIORITY="${4:-normal}"
PORT="${ANNOUNCE_PORT:-8788}"

python3 - "$WHEN" "$SOURCE" "$TEXT" "$PRIORITY" "$PORT" <<'PY' >/dev/null 2>&1 &
import datetime, json, sys, time, urllib.request
when, source, text, priority, port = sys.argv[1:6]
if ":" in when:
    hh, mm = map(int, when.split(":", 1))
    now = datetime.datetime.now()
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    delay = (target - now).total_seconds()
else:
    delay = max(1.0, float(when) * 60.0)

time.sleep(delay)
payload = json.dumps({
    "source": source,
    "event": "decision" if priority == "urgent" else "done",
    "title": "定时提醒",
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
    urllib.request.urlopen(req, timeout=5)
except Exception:
    pass
PY
echo "Scheduled reminder: [$WHEN] ($SOURCE) -> $TEXT"
