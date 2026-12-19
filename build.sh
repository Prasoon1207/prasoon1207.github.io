#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if command -v python3 >/dev/null 2>&1; then
    echo "⚡ Building site using Python (build.py)..."
    exec python3 "$DIR/build.py"
else
    echo "❌ Error: Python 3 is required to run build.py." >&2
    exit 1
fi
