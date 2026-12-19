#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

TITLE="${1:-}"
if [ -z "$TITLE" ]; then
    printf '%s' "Enter post title: "
    read -r TITLE
fi

if [ -z "$TITLE" ]; then
    echo "❌ Post title cannot be empty." >&2
    exit 1
fi

TODAY="$(date +"%Y-%m-%d")"
# Slugify title (Bash 3.2 + BSD/GNU sed compatible)
SLUG="$(printf '%s' "$TITLE" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/-/g; s/^-+//; s/-+$//')"
if [ -z "$SLUG" ]; then
    echo "❌ Could not generate a valid ASCII slug from title. Include at least one letter or digit." >&2
    exit 1
fi

FILENAME="content/${TODAY}-${SLUG}.md"
mkdir -p content

if [ -f "$FILENAME" ]; then
    echo "⚠️ File $FILENAME already exists." >&2
    exit 1
fi

# Escape backslashes and double quotes for safe YAML front matter
SAFE_TITLE="$(printf '%s' "$TITLE" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"

cat <<EOF > "$FILENAME"
---
title: "${SAFE_TITLE}"
date: ${TODAY}
reading_time: 3
---

Write your post content here in Markdown...

### Section Heading

* Point 1
* Point 2

Inline math: \$x^2 + y^2 = z^2\$

Block equation:
\$\$
f(x) = \\int_{-\\infty}^\\infty e^{-t^2} dt
\$\$
EOF

echo "✅ Created new post draft: $FILENAME"
echo "👉 Open and edit this file, then run ./build.sh and ./preview.sh to test!"
