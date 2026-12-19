#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

if ! command -v git >/dev/null 2>&1; then
    echo "❌ Error: git was not found in PATH." >&2
    exit 1
fi
GIT="$(command -v git)"

if ! command -v python3 >/dev/null 2>&1; then
    echo "❌ Error: Python 3 was not found in PATH." >&2
    exit 1
fi

CURRENT_BRANCH="$("$GIT" rev-parse --abbrev-ref HEAD)"
if [ "$CURRENT_BRANCH" != "main" ]; then
    echo "❌ Error: Refusing to publish from branch '$CURRENT_BRANCH' (expected 'main')." >&2
    exit 1
fi

echo "🔄 1. Pulling latest remote changes..."
if [ -n "$("$GIT" status --porcelain)" ]; then
    echo "ℹ️ Working tree has local edits; fetching origin/main without discarding local work."
    "$GIT" fetch origin main
    BEHIND="$("$GIT" rev-list --count HEAD..origin/main 2>/dev/null || echo 0)"
    if [ "$BEHIND" -gt 0 ]; then
        echo "❌ Error: Local branch is behind origin/main by $BEHIND commit(s). Commit/stash and rebase first." >&2
        exit 1
    fi
else
    "$GIT" pull --rebase origin main
fi

echo "⚽ 2. Refreshing FPL mood score..."
if ! python3 "$DIR/scripts/update_fpl.py"; then
    echo "⚠️ Warning: Could not refresh FPL score; continuing with existing fpl.json." >&2
fi

echo "📦 3. Building blog..."
bash "$DIR/build.sh"

echo ""
echo "🔍 4. Git status:"
"$GIT" status -s

if [ -z "$("$GIT" status --porcelain)" ]; then
    echo "ℹ️ Nothing to commit. Working tree is clean."
    exit 0
fi

echo ""
MSG="${1:-}"
if [ -z "$MSG" ]; then
    printf '%s' "Enter commit message (or press enter for default 'Update blog'): "
    read -r MSG
fi

if [ -z "$MSG" ]; then
    MSG="Update blog"
fi

printf '%s' "Stage all listed changes and push to origin/main? [y/N]: "
read -r CONFIRM
case "$CONFIRM" in
    y|Y|yes|YES)
        ;;
    *)
        echo "Aborted before staging/pushing."
        exit 0
        ;;
esac

echo ""
echo "🚀 5. Committing and pushing to GitHub..."
"$GIT" add -A
if "$GIT" diff --cached --quiet; then
    echo "ℹ️ No staged changes to commit."
    exit 0
fi

"$GIT" commit -m "$MSG"
"$GIT" push origin main

echo ""
echo "🎉 Published! Your updates will be live in 1-2 minutes at https://prasoon1207.github.io/"
