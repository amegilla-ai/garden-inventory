#!/usr/bin/env bash
# Restart the dev web app cleanly on :8077 (or $PORT).
#
# Kills any running `garden serve`, starts a fresh one fully detached so it
# survives the calling shell, waits until it answers, and reports. Always
# exits 0 on success - no exit-144 noise from pkill killing the old process.

set -u
PORT="${PORT:-8077}"
LOG="/tmp/garden-serve.log"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Stop any existing server; ignore "no process" (pkill exits 1 then).
pkill -f "garden serve" 2>/dev/null || true

# Wait for the port to free up (max ~5s).
for _ in $(seq 1 10); do
  pgrep -f "garden serve" >/dev/null || break
  sleep 0.5
done

# Start detached: setsid + nohup so it outlives this script and its shell.
cd "$ROOT"
# shellcheck disable=SC1091
source ~/Projects/.venv/bin/activate
setsid nohup garden serve --port "$PORT" >"$LOG" 2>&1 &
disown 2>/dev/null || true

# Wait until it answers.
for _ in $(seq 1 30); do
  if curl -s -o /dev/null "http://localhost:$PORT/"; then
    echo "garden serve up on :$PORT (log: $LOG)"
    exit 0
  fi
  sleep 0.5
done

echo "garden serve did not come up on :$PORT - see $LOG" >&2
tail -15 "$LOG" >&2
exit 1
