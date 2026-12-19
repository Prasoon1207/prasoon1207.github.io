"""Deterministic Python stdlib Markdown-to-HTML parser with MathJax support."""

import html
import re
import urllib.parse
from typing import List, Optional, Tuple

ALLOWED_URL_SCHEMES = frozenset({"http", "https", "mailto"})

_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_BLOCK_MATH_INLINE_RE = re.compile(r"\$\$(.*?)\$\$", re.DOTALL)
_INLINE_MATH_RE = re.compile(r"\$([^\n\$]+)\$")
_LINK_RE = re.compile(r"\[([^\[\]]+)\]\(((?:[^()]|\([^()]*\))+)\)")
_BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
_ITALIC_STAR_RE = re.compile(r"\*(.*?)\*")
_ITALIC_UNDERSCORE_RE = re.compile(r"(?<!\w)_(.*?)_(?!\w)")
_ORDERED_LIST_RE = re.compile(r"^(\d+)\.(?:\s+(.*)|$)")
_TABLE_SEP_RE = re.compile(r"^[\s|:-]+$")

_RAW_HTML_START_RE = re.compile(r"^<(div|figure|video|section|style|script)\b", re.IGNORECASE)
_RAW_HTML_OPEN_RE = re.compile(r"<(div|figure|video|section|script|style)\b", re.IGNORECASE)
_RAW_HTML_CLOSE_RE = re.compile(r"</(div|figure|video|section|script|style)\s*>", re.IGNORECASE)
_CODE_LANG_CLEAN_RE = re.compile(r"[^A-Za-z0-9_+-]")


def sanitize_url(url: str) -> Optional[str]:
    """Return a safe URL or None if the scheme/format is disallowed."""
    cleaned = url.strip()
    if not cleaned:
        return None

    # Check both raw and HTML-unescaped text so entity-encoded schemes, control chars,
    # or protocol-relative prefixes cannot slip through
    for candidate in (cleaned, html.unescape(cleaned)):
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
            return None
        normalized = candidate.strip()
        if not normalized:
            return None
        if normalized.startswith(("//", "\\\\", "/\\", "\\/")):
            return None
        parsed = urllib.parse.urlsplit(normalized)
        if parsed.scheme:
            scheme = parsed.scheme.lower()
            if scheme not in ALLOWED_URL_SCHEMES:
                return None
            if scheme in ("http", "https") and not parsed.netloc:
                return None

    return cleaned


def _apply_emphasis(text: str) -> str:
    text = _BOLD_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_STAR_RE.sub(r"<i>\1</i>", text)
    text = _ITALIC_UNDERSCORE_RE.sub(r"<i>\1</i>", text)
    return text


def parse_inline_styles(text: str) -> str:
    """Convert inline markdown (code, math, links, bold, italics) safely to HTML."""
    code_spans: List[str] = []
    math_spans: List[str] = []
    links: List[Tuple[str, str]] = []

    def _save_code(match: re.Match) -> str:
        idx = len(code_spans)
        code_spans.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    def _save_math(match: re.Match) -> str:
        idx = len(math_spans)
        math_spans.append(match.group(0))
        return f"\x00MATH{idx}\x00"

    def _save_link(match: re.Match) -> str:
        idx = len(links)
        links.append((match.group(1), match.group(2)))
        return f"\x00LINK{idx}\x00"

    # 1. Protect inline `code` first so `$` or `_` inside code is never mangled
    text = _CODE_SPAN_RE.sub(_save_code, text)

    # 2. Protect inline LaTeX math ($$...$$ and $...$) so `_` and `*` stay intact
    text = _BLOCK_MATH_INLINE_RE.sub(_save_math, text)
    text = _INLINE_MATH_RE.sub(_save_math, text)

    # 3. Protect [label](url) links before italicizing underscores in URLs
    text = _LINK_RE.sub(_save_link, text)

    # 4. Bold and italics on remaining prose
    text = _apply_emphasis(text)

    # 5. Restore links with strict URL allowlist and attribute escaping
    for idx, (label, raw_url) in enumerate(links):
        styled_label = _apply_emphasis(label)
        safe_url = sanitize_url(raw_url)
        if safe_url is not None:
            escaped_url = html.escape(safe_url, quote=True)
            replacement = f'<a href="{escaped_url}">{styled_label}</a>'
        else:
            replacement = styled_label
        text = text.replace(f"\x00LINK{idx}\x00", replacement)

    # 6. Restore math and code spans (code spans inside link labels are restored here too)
    for idx, math_raw in enumerate(math_spans):
        text = text.replace(f"\x00MATH{idx}\x00", math_raw)

    for idx, span_html in enumerate(code_spans):
        text = text.replace(f"\x00CODE{idx}\x00", span_html)

    return text


def _sanitize_code_lang(lang: str) -> str:
    return _CODE_LANG_CLEAN_RE.sub("", lang.strip())


def _is_table_separator(row: str) -> bool:
    return bool(_TABLE_SEP_RE.match(row)) and "-" in row


def _split_table_row(row: str) -> List[str]:
    return [cell.strip() for cell in row.strip("|").split("|")]


def parse_markdown(text: str) -> str:
    """Convert Markdown text to indented HTML suitable for post_template.html."""
    lines = text.split("\n")
    html_lines: List[str] = []

    in_list = False
    in_ordered_list = False
    in_blockquote = False
    in_paragraph = False
    in_code_block = False
    code_lang = ""
    code_buffer: List[str] = []
    in_math_block = False
    math_buffer: List[str] = []
    in_table = False
    table_rows: List[str] = []
    raw_html_depth = 0

    def _flush_code_block() -> None:
        nonlocal in_code_block, code_lang, code_buffer
        escaped_code = html.escape("\n".join(code_buffer))
        safe_lang = _sanitize_code_lang(code_lang)
        cls_attr = f' class="language-{safe_lang}"' if safe_lang else ""
        html_lines.append(f"            <pre><code{cls_attr}>{escaped_code}</code></pre>")
        in_code_block = False
        code_lang = ""
        code_buffer = []

    def _flush_math_block() -> None:
        nonlocal in_math_block, math_buffer
        html_lines.append("            <p>")
        html_lines.append("                $$")
        for math_line in math_buffer:
            html_lines.append(f"                {math_line}")
        html_lines.append("                $$")
        html_lines.append("            </p>")
        in_math_block = False
        math_buffer = []

    def _close_blocks() -> None:
        nonlocal in_list, in_ordered_list, in_blockquote, in_paragraph, in_table, table_rows
        if in_list:
            html_lines.append("            </ul>")
            in_list = False
        if in_ordered_list:
            html_lines.append("            </ol>")
            in_ordered_list = False
        if in_blockquote:
            html_lines.append("            </blockquote>")
            in_blockquote = False
        if in_paragraph:
            html_lines.append("            </p>")
            in_paragraph = False
        if in_table and table_rows:
            html_lines.append('            <div class="table-scroll">')
            html_lines.append("              <table>")
            header_cells = _split_table_row(table_rows[0])
            html_lines.append("                <thead><tr>")
            for cell in header_cells:
                html_lines.append(f"                  <th>{parse_inline_styles(cell)}</th>")
            html_lines.append("                </tr></thead>")
            body_start = 2 if len(table_rows) > 1 and _is_table_separator(table_rows[1]) else 1
            html_lines.append("                <tbody>")
            for row in table_rows[body_start:]:
                cells = _split_table_row(row)
                html_lines.append("                  <tr>")
                for cell in cells:
                    html_lines.append(f"                    <td>{parse_inline_styles(cell)}</td>")
                html_lines.append("                  </tr>")
            html_lines.append("                </tbody>")
            html_lines.append("              </table>")
            html_lines.append("            </div>")
            in_table = False
            table_rows = []

    for line in lines:
        line_raw = line.rstrip("\r\n")
        stripped = line_raw.strip()

        # 1. Fenced code blocks (```lang ... ```) — verbatim, never math-parsed
        if stripped.startswith("```"):
            if not in_code_block:
                _close_blocks()
                in_code_block = True
                code_lang = stripped[3:].strip()
                code_buffer = []
            else:
                _flush_code_block()
            continue

        if in_code_block:
            code_buffer.append(line_raw)
            continue

        # 2. Multi-line display math blocks ($$ on its own line)
        if stripped == "$$":
            if not in_math_block:
                _close_blocks()
                in_math_block = True
                math_buffer = []
            else:
                _flush_math_block()
            continue

        if in_math_block:
            math_buffer.append(line_raw)
            continue

        # 3. Raw HTML block passthrough (author-authored widgets, figures, videos)
        if raw_html_depth > 0:
            html_lines.append(line_raw)
            opens = len(_RAW_HTML_OPEN_RE.findall(line_raw))
            closes = len(_RAW_HTML_CLOSE_RE.findall(line_raw))
            raw_html_depth = max(0, raw_html_depth + opens - closes)
            continue

        if _RAW_HTML_START_RE.match(stripped):
            _close_blocks()
            html_lines.append(line_raw)
            opens = len(_RAW_HTML_OPEN_RE.findall(line_raw))
            closes = len(_RAW_HTML_CLOSE_RE.findall(line_raw))
            raw_html_depth = max(0, opens - closes)
            continue

        # 4. Markdown tables
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            if not in_table:
                _close_blocks()
                in_table = True
                table_rows = []
            table_rows.append(stripped)
            continue
        elif in_table:
            _close_blocks()

        # 5. Blank line closes active blocks
        if not stripped:
            _close_blocks()
            continue

        # 6. Horizontal rule
        if stripped in ("---", "***", "___"):
            _close_blocks()
            html_lines.append("            <hr>")
            continue

        # 7. Headings (# through ####)
        heading_matched = False
        for level, prefix in ((4, "#### "), (3, "### "), (2, "## "), (1, "# ")):
            if stripped.startswith(prefix):
                _close_blocks()
                heading_text = parse_inline_styles(stripped[len(prefix) :])
                html_lines.append(f"            <h{level}>{heading_text}</h{level}>")
                heading_matched = True
                break
        if heading_matched:
            continue

        # 8. Blockquotes
        if stripped.startswith("> "):
            if in_paragraph:
                html_lines.append("            </p>")
                in_paragraph = False
            if in_list or in_ordered_list:
                _close_blocks()
            if not in_blockquote:
                html_lines.append("            <blockquote>")
                in_blockquote = True
            html_lines.append(f"                <p>{parse_inline_styles(stripped[2:])}</p>")
            continue

        # 9. Bullet lists
        if stripped.startswith("* ") or stripped.startswith("- "):
            if in_paragraph or in_ordered_list or in_blockquote:
                _close_blocks()
            if not in_list:
                html_lines.append("            <ul>")
                in_list = True
            html_lines.append(f"                <li>{parse_inline_styles(stripped[2:])}</li>")
            continue

        # 10. Ordered lists
        ol_match = _ORDERED_LIST_RE.match(stripped)
        if ol_match:
            if in_paragraph or in_list or in_blockquote:
                _close_blocks()
            if not in_ordered_list:
                html_lines.append("            <ol>")
                in_ordered_list = True
            ol_content = ol_match.group(2) or ""
            html_lines.append(f"                <li>{parse_inline_styles(ol_content)}</li>")
            continue

        # 11. Regular paragraph
        if in_list or in_ordered_list or in_blockquote:
            _close_blocks()
        if not in_paragraph:
            html_lines.append("            <p>")
            in_paragraph = True
        html_lines.append(f"                {parse_inline_styles(stripped)}")

    # Flush any unclosed fences/blocks cleanly at EOF
    if in_code_block:
        _flush_code_block()
    if in_math_block:
        _flush_math_block()
    _close_blocks()

    return "\n".join(html_lines)
