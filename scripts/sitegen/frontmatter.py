"""Front-matter parsing and post metadata helpers."""

from datetime import datetime
from typing import Dict, Tuple


def _strip_matching_quotes(value: str) -> str:
    """Strip a matching pair of single or double quotes and unescape basic YAML escapes."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        inner = value[1:-1]
        if value[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Split optional YAML-style front matter from markdown body content."""
    metadata: Dict[str, str] = {}
    content = text

    if text.startswith("---"):
        lines = text.splitlines()
        if lines and lines[0].strip() == "---":
            closing_idx = None
            for idx in range(1, len(lines)):
                if lines[idx].strip() == "---":
                    closing_idx = idx
                    break
            if closing_idx is not None:
                for line in lines[1:closing_idx]:
                    if ":" in line:
                        key, val = line.split(":", 1)
                        key_clean = key.strip().lower()
                        if key_clean:
                            metadata[key_clean] = _strip_matching_quotes(val)
                content = "\n".join(lines[closing_idx + 1 :]).strip()

    return metadata, content


def parse_markdown_file(filepath: str) -> Tuple[Dict[str, str], str]:
    """Read a UTF-8 markdown file and return (metadata, content)."""
    with open(filepath, "r", encoding="utf-8") as handle:
        return parse_frontmatter(handle.read())


def format_date(date_str: str) -> str:
    """Format an ISO YYYY-MM-DD date string into a human-readable date."""
    try:
        parsed = datetime.strptime(date_str, "%Y-%m-%d")
        return parsed.strftime("%B %d, %Y")
    except ValueError:
        return date_str


def estimate_reading_time(content_md: str, metadata: Dict[str, str]) -> str:
    """Return explicit reading_time metadata or estimate from word count (~200 wpm)."""
    explicit = metadata.get("reading_time", "").strip()
    if explicit:
        return explicit
    word_count = len(content_md.split())
    return str(max(1, round(word_count / 200)))
