"""Unit tests for scripts.sitegen.markdown_parser."""

import unittest

from scripts.sitegen.markdown_parser import (
    parse_inline_styles,
    parse_markdown,
    sanitize_url,
)


class TestSanitizeUrl(unittest.TestCase):
    def test_allows_safe_urls(self):
        for url in (
            "https://example.com/a?b=1&c=2",
            "http://example.com",
            "mailto:test@example.com",
            "2026-09-21-multi-agent-systems.html",
            "../index.html",
            "#section-1",
            "/post/demo.html",
        ):
            self.assertEqual(sanitize_url(url), url)

    def test_blocks_unsafe_schemes_and_protocol_relative(self):
        for url in (
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "java\tscript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox(1)",
            "&#106;avascript:alert(1)",
            "&#32;javascript:alert(1)",
            "&#9;javascript:alert(1)",
            "//evil.example/phish",
            "\\\\evil.example/phish",
            "/\\evil.example/phish",
            "\\/evil.example/phish",
            "https:",
            "",
        ):
            self.assertIsNone(sanitize_url(url), f"Expected {url!r} to be rejected")


class TestInlineStyles(unittest.TestCase):
    def test_inline_code_protects_underscores_and_escapes_html(self):
        out = parse_inline_styles("Use `left_hip_pitch` and `<action_chunk>` with _italics_.")
        self.assertIn("<code>left_hip_pitch</code>", out)
        self.assertIn("<code>&lt;action_chunk&gt;</code>", out)
        self.assertIn("<i>italics</i>", out)

    def test_code_inside_link_label_is_preserved(self):
        out = parse_inline_styles("See [`microduck-harness`](https://github.com/Prasoon1207/microduck-harness).")
        self.assertEqual(
            out,
            'See <a href="https://github.com/Prasoon1207/microduck-harness"><code>microduck-harness</code></a>.',
        )

    def test_link_with_balanced_parens_and_preceding_brackets(self):
        out = parse_inline_styles("Note [1] see [Wiki](https://en.wikipedia.org/wiki/Foo_(bar)).")
        self.assertEqual(
            out,
            'Note [1] see <a href="https://en.wikipedia.org/wiki/Foo_(bar)">Wiki</a>.',
        )

    def test_link_blocks_javascript_and_escapes_attribute_quotes(self):
        xss = parse_inline_styles("[click](javascript:alert(1))")
        self.assertNotIn("<a ", xss)
        self.assertEqual(xss, "click")

        attr = parse_inline_styles('[x](https://example.com/" onclick="alert(1))')
        self.assertIn("&quot;", attr)
        self.assertNotIn('" onclick="', attr)

    def test_inline_math_is_protected_from_emphasis_and_code_protects_dollars(self):
        out = parse_inline_styles("Cost is `$5 + $6` while $\\tau_{a_b}$ stays math.")
        self.assertIn("<code>$5 + $6</code>", out)
        self.assertIn("$\\tau_{a_b}$", out)
        self.assertNotIn("<i>", out)


class TestBlockParser(unittest.TestCase):
    def test_fenced_code_block_escapes_html_sanitizes_lang_and_ignores_dollars(self):
        md = '```python" onclick="alert(1)\nprice = "$10 + $20"\ntag = "<goal>"\n```'
        out = parse_markdown(md)
        self.assertIn('<pre><code class="language-pythononclickalert1">', out)
        self.assertIn('price = &quot;$10 + $20&quot;', out)
        self.assertIn('tag = &quot;&lt;goal&gt;&quot;', out)

    def test_unclosed_fenced_code_flushes_at_eof(self):
        md = "```bash\necho hello"
        out = parse_markdown(md)
        self.assertIn('<pre><code class="language-bash">echo hello</code></pre>', out)

    def test_markdown_table_uses_table_scroll_class_without_inline_styles(self):
        md = (
            "| Task | Metric |\n"
            "| :--- | :---: |\n"
            "| `deep_bow` | $0.089\\text{ m}$ |\n"
        )
        out = parse_markdown(md)
        self.assertIn('<div class="table-scroll">', out)
        self.assertIn("<table>", out)
        self.assertNotIn("style=", out)
        self.assertIn("<th>Task</th>", out)
        self.assertIn("<td><code>deep_bow</code></td>", out)
        self.assertIn("<td>$0.089\\text{ m}$</td>", out)

    def test_raw_html_widget_passthrough_preserved(self):
        md = (
            '<div id="md-widget-demo" class="md-harness-widget">\n'
            '  <video src="../images/demo.mp4"></video>\n'
            "  <script>console.log('ok');</script>\n"
            "</div>\n\n"
            "After widget."
        )
        out = parse_markdown(md)
        self.assertIn('<div id="md-widget-demo" class="md-harness-widget">', out)
        self.assertIn("<script>console.log('ok');</script>", out)
        self.assertIn("<p>\n                After widget.\n            </p>", out)

    def test_multiline_display_math_block(self):
        md = "$$\nf(x) = \\int_{-\\infty}^\\infty e^{-t^2} dt\n$$"
        out = parse_markdown(md)
        self.assertIn("$$", out)
        self.assertIn("e^{-t^2}", out)
        self.assertNotIn("<i>", out)

    def test_lists_blockquotes_headings_and_hr(self):
        md = (
            "## Heading\n\n"
            "> A quote\n\n"
            "* item 1\n"
            "* item 2\n\n"
            "1. first\n"
            "2. second\n\n"
            "---"
        )
        out = parse_markdown(md)
        self.assertIn("<h2>Heading</h2>", out)
        self.assertIn("<blockquote>", out)
        self.assertIn("<ul>", out)
        self.assertIn("<ol>", out)
        self.assertIn("<hr>", out)


if __name__ == "__main__":
    unittest.main()
