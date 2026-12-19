"""Static site compilation pipeline."""

import html
import os
import re
import sys
import tempfile
import urllib.parse
from datetime import datetime
from typing import Dict, List

from .frontmatter import estimate_reading_time, format_date, parse_markdown_file
from .markdown_parser import parse_markdown

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CONTENT_DIR = os.path.join(BASE_DIR, "content")

_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")


def render_template(template_text: str, context: Dict[str, str]) -> str:
    """Perform single-pass replacement of known {placeholder} tokens.

    Unlike str.format(), unknown braces (e.g. inline JS or CSS) are left
    untouched and replaced values are never re-scanned for placeholders.
    """

    def _replace(match: re.Match) -> str:
        key = match.group(1)
        if key in context:
            return context[key]
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, template_text)


def _atomic_write_text(filepath: str, content: str) -> None:
    """Write UTF-8 text atomically to avoid partially written files during live preview."""
    parent = os.path.dirname(os.path.abspath(filepath))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".sitegen-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, filepath)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _ensure_within_directory(base_dir: str, target_path: str) -> str:
    real_base = os.path.realpath(base_dir)
    real_target = os.path.realpath(target_path)
    if real_target != real_base and not real_target.startswith(real_base + os.sep):
        raise ValueError(f"Refusing to write outside target directory: {target_path}")
    return target_path


def init_directories(base_dir: str = BASE_DIR) -> None:
    """Ensure required build directories exist."""
    for folder_name in ("content", "post", "templates"):
        folder = os.path.join(base_dir, folder_name)
        if not os.path.exists(folder):
            os.makedirs(folder, exist_ok=True)
            print(f"Created folder: {folder_name}")


def build_site(base_dir: str = BASE_DIR) -> List[Dict[str, str]]:
    """Compile all markdown posts in content/ and regenerate index.html."""
    init_directories(base_dir)

    content_dir = os.path.join(base_dir, "content")
    post_dir = os.path.join(base_dir, "post")
    templates_dir = os.path.join(base_dir, "templates")

    post_template_path = os.path.join(templates_dir, "post_template.html")
    index_template_path = os.path.join(templates_dir, "index_template.html")

    if not os.path.exists(post_template_path) or not os.path.exists(index_template_path):
        print("Error: Templates are missing in templates/ folder.", file=sys.stderr)
        sys.exit(1)

    with open(post_template_path, "r", encoding="utf-8") as handle:
        post_template = handle.read()

    with open(index_template_path, "r", encoding="utf-8") as handle:
        index_template = handle.read()

    md_files = sorted(
        f
        for f in os.listdir(content_dir)
        if f.endswith(".md") and os.path.isfile(os.path.join(content_dir, f))
    )
    if not md_files:
        print("No markdown (.md) files found in content/ directory. Index will show a 'coming soon' placeholder.")

    posts: List[Dict[str, str]] = []
    print(f"Found {len(md_files)} posts to process.")

    for md_file in md_files:
        md_path = os.path.join(content_dir, md_file)
        metadata, content_md = parse_markdown_file(md_path)

        base_name = os.path.splitext(md_file)[0]
        title = metadata.get("title", base_name.replace("-", " ").title())
        date_str = metadata.get("date", datetime.today().strftime("%Y-%m-%d"))
        formatted_date = format_date(date_str)
        reading_time = estimate_reading_time(content_md, metadata)

        content_html = parse_markdown(content_md)

        post_html = render_template(
            post_template,
            {
                "title": html.escape(title, quote=True),
                "formatted_date": html.escape(formatted_date, quote=True),
                "reading_time": html.escape(reading_time, quote=True),
                "content": content_html,
            },
        )

        filename = f"{base_name}.html"
        output_path = _ensure_within_directory(post_dir, os.path.join(post_dir, filename))
        _atomic_write_text(output_path, post_html)
        print(f" Compiled: content/{md_file} -> post/{filename}")

        posts.append(
            {
                "title": title,
                "date": date_str,
                "filename": filename,
            }
        )

    # Sort posts newest-first deterministically
    posts.sort(key=lambda item: (item["date"], item["filename"]), reverse=True)

    if posts:
        list_items = []
        for post in posts:
            safe_date = html.escape(post["date"], quote=True)
            safe_title = html.escape(post["title"], quote=True)
            encoded_filename = urllib.parse.quote(post["filename"])
            list_items.append(
                "                <li>\n"
                f'                    <span class="meta">[{safe_date}]</span> &ndash; \n'
                f'                    <a href="post/{encoded_filename}">{safe_title}</a>\n'
                "                </li>"
            )
        posts_list_html = "\n".join(list_items)
    else:
        posts_list_html = '                <li class="meta">The first one is coming soon.</li>'

    index_html = render_template(
        index_template,
        {"posts_list": posts_list_html},
    )

    index_path = os.path.join(base_dir, "index.html")
    _atomic_write_text(index_path, index_html)
    print(" Compiled: Rebuilt main index.html successfully!")
    print("🎉 Build complete! Open index.html in a browser to preview.")
    return posts
