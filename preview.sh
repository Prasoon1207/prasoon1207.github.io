#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

PORT="${1:-8000}"

# Validate PORT is an integer in 1024..65535
case "$PORT" in
    ''|*[!0-9]*)
        echo "❌ Error: Port must be an integer between 1024 and 65535." >&2
        exit 1
        ;;
esac
if [ "$PORT" -lt 1024 ] || [ "$PORT" -gt 65535 ]; then
    echo "❌ Error: Port must be between 1024 and 65535." >&2
    exit 1
fi

# Stop a stale preview_server.py on this port (never kill unrelated processes)
if command -v lsof >/dev/null 2>&1; then
    PREV_PIDS="$(lsof -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null || true)"
    if [ -n "$PREV_PIDS" ]; then
        for pid in $PREV_PIDS; do
            CMD="$(ps -p "$pid" -o args= 2>/dev/null || true)"
            case "$CMD" in
                *preview_server.py*)
                    echo "🧹 Stopping previous preview_server.py process (PID $pid) on port $PORT..."
                    kill -TERM "$pid" 2>/dev/null || true
                    sleep 1
                    ;;
            esac
        done
    fi

    # If port is still occupied by another app, advance to the next free port
    while lsof -iTCP:"$PORT" -sTCP:LISTEN -t >/dev/null 2>&1; do
        PORT=$((PORT + 1))
        if [ "$PORT" -gt 65535 ]; then
            echo "❌ Error: No available TCP port found." >&2
            exit 1
        fi
    done
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "❌ Error: Python 3 is required to run the preview server." >&2
    exit 1
fi

echo "======================================================="
echo " 🌐 Starting local blog preview at http://127.0.0.1:$PORT"
echo " Press Ctrl+C to stop the server"
echo "======================================================="

# Refresh FPL score if network is available (non-fatal offline)
if ! python3 "$DIR/scripts/update_fpl.py" >/dev/null 2>&1; then
    echo "ℹ️ Skipping live FPL refresh (offline or API unavailable); using existing fpl.json."
fi

# Open browser on macOS after brief startup delay
if command -v open >/dev/null 2>&1; then
    (sleep 1 && open "http://127.0.0.1:$PORT") &
fi

# Start localhost-only server (preview_server.py performs the initial build)
if [ -f "$DIR/scripts/preview_server.py" ]; then
    python3 "$DIR/scripts/preview_server.py" "$PORT"
else
    bash "$DIR/build.sh"
    python3 -m http.server "$PORT" --bind 127.0.0.1
fi
