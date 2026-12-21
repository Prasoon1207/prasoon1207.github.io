"""Unit tests for scripts.sitegen.builder."""

import os
import tempfile
import unittest

from scripts.sitegen.builder import build_site, render_template


class TestRenderTemplate(unittest.TestCase):
    def test_single_pass_replacement_ignores_js_braces_and_prevents_double_sub(self):
        template = "<script>if (x) { return 1; }</script><h1>{title}</h1><div>{content}</div>"
        rendered = render_template(
            template,
            {
                "title": "Demo",
                "content": "Literal {title} should stay literal.",
            },
        )
        self.assertEqual(
            rendered,
            "<script>if (x) { return 1; }</script><h1>Demo</h1><div>Literal {title} should stay literal.</div>",
        )


class TestBuildSite(unittest.TestCase):
    def _create_fixture_site(self, tmpdir):
        os.makedirs(os.path.join(tmpdir, "templates"))
        os.makedirs(os.path.join(tmpdir, "content"))
        with open(os.path.join(tmpdir, "templates", "index_template.html"), "w", encoding="utf-8") as f:
            f.write("<!DOCTYPE html><html><body><ul>\n{posts_list}\n</ul></body></html>")
        with open(os.path.join(tmpdir, "templates", "post_template.html"), "w", encoding="utf-8") as f:
            f.write(
                "<!DOCTYPE html><html><head><title>{title}</title></head>"
                "<body><h1>{title}</h1><p>{formatted_date} ({reading_time} min)</p>"
                "<article>{content}</article></body></html>"
            )

    def test_escapes_frontmatter_metadata_and_sorts_deterministically(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_fixture_site(tmpdir)
            with open(os.path.join(tmpdir, "content", "2026-01-01-a.md"), "w", encoding="utf-8") as f:
                f.write('---\ntitle: <script>alert(1)</script> & "Quotes"\ndate: 2026-01-01\nreading_time: 2<b>x</b>\n---\nHello.')
            with open(os.path.join(tmpdir, "content", "2026-02-01-b.md"), "w", encoding="utf-8") as f:
                f.write("---\ntitle: Newer Post\ndate: 2026-02-01\n---\nBody.")

            posts = build_site(base_dir=tmpdir)
            self.assertEqual([p["filename"] for p in posts], ["2026-02-01-b.html", "2026-01-01-a.html"])

            with open(os.path.join(tmpdir, "post", "2026-01-01-a.html"), "r", encoding="utf-8") as f:
                post_html = f.read()
            self.assertNotIn("<script>alert(1)</script>", post_html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;Quotes&quot;", post_html)
            self.assertIn("2&lt;b&gt;x&lt;/b&gt;", post_html)

            with open(os.path.join(tmpdir, "index.html"), "r", encoding="utf-8") as f:
                index_html = f.read()
            self.assertLess(index_html.index("2026-02-01-b.html"), index_html.index("2026-01-01-a.html"))
            self.assertNotIn("<script>alert(1)</script>", index_html)
            # Does not create extraneous directories or duplicate post/fpl.json
            self.assertEqual(set(os.listdir(tmpdir)), {"content", "post", "templates", "index.html"})
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "post", "fpl.json")))

    def test_empty_content_renders_placeholder(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self._create_fixture_site(tmpdir)
            posts = build_site(base_dir=tmpdir)
            self.assertEqual(posts, [])
            with open(os.path.join(tmpdir, "index.html"), "r", encoding="utf-8") as f:
                self.assertIn("The first one is coming soon.", f.read())

    def test_real_posts_and_rich_fixture_parse_cleanly_without_placeholder_leaks(self):
        from scripts.sitegen.builder import CONTENT_DIR
        from scripts.sitegen.frontmatter import parse_markdown_file
        from scripts.sitegen.markdown_parser import parse_markdown

        mas_path = os.path.join(CONTENT_DIR, "2026-09-21-multi-agent-systems.md")
        meta, body = parse_markdown_file(mas_path)
        self.assertEqual(meta["title"], "The Illusion of Human-Like Collaboration")
        rendered = parse_markdown(body)
        self.assertNotIn("\x00", rendered)
        self.assertIn('href="https://twitter.com/PRASNLP"', rendered)
        self.assertIn('href="mailto:prasoonbajpai786@gmail.com"', rendered)

        rich_md = (
            "See [`example-repo`](https://example.com/repo).\n\n"
            "```python\n"
            "x = '<tag>'\n"
            "```\n\n"
            "| Col A | Col B |\n"
            "| :--- | :---: |\n"
            "| `val_1` | $0.5\\text{ s}$ |\n\n"
            '<div id="demo-widget" class="custom-widget"><p>Widget</p></div>\n\n'
            "$$\\tau = \\sqrt{h / g}$$\n"
        )
        rich_html = parse_markdown(rich_md)
        self.assertNotIn("\x00", rich_html)
        self.assertIn('<pre><code class="language-python">', rich_html)
        self.assertIn('<div class="table-scroll">', rich_html)
        self.assertIn('id="demo-widget"', rich_html)
        self.assertIn("$$\\tau = \\sqrt{h / g}$$", rich_html)
        self.assertIn('href="https://example.com/repo"><code>example-repo</code></a>', rich_html)


if __name__ == "__main__":
    unittest.main()
