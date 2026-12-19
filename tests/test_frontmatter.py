"""Unit tests for scripts.sitegen.frontmatter."""

import unittest

from scripts.sitegen.frontmatter import (
    estimate_reading_time,
    format_date,
    parse_frontmatter,
)


class TestFrontmatter(unittest.TestCase):
    def test_parses_standard_frontmatter(self):
        raw = '---\ntitle: "Hello: World"\ndate: 2026-11-10\nreading_time: 7\n---\n\nBody text.\n'
        meta, content = parse_frontmatter(raw)
        self.assertEqual(meta["title"], "Hello: World")
        self.assertEqual(meta["date"], "2026-11-10")
        self.assertEqual(meta["reading_time"], "7")
        self.assertEqual(content, "Body text.")

    def test_handles_escaped_quotes_in_double_quoted_title(self):
        raw = '---\ntitle: "A \\"Quoted\\" Title"\ndate: 2026-09-21\n---\nBody'
        meta, content = parse_frontmatter(raw)
        self.assertEqual(meta["title"], 'A "Quoted" Title')
        self.assertEqual(content, "Body")

    def test_handles_body_with_horizontal_rules(self):
        raw = "---\ntitle: Post\ndate: 2026-09-21\n---\n\nIntro\n\n---\n\nNext section"
        meta, content = parse_frontmatter(raw)
        self.assertEqual(meta["title"], "Post")
        self.assertIn("---", content)
        self.assertIn("Next section", content)

    def test_missing_frontmatter_returns_full_text(self):
        raw = "# Just Markdown\n\nHello"
        meta, content = parse_frontmatter(raw)
        self.assertEqual(meta, {})
        self.assertEqual(content, raw)

    def test_format_date_valid_and_fallback(self):
        self.assertEqual(format_date("2026-11-10"), "November 10, 2026")
        self.assertEqual(format_date("not-a-date"), "not-a-date")

    def test_estimate_reading_time(self):
        self.assertEqual(estimate_reading_time("hello world", {}), "1")
        self.assertEqual(estimate_reading_time("word " * 600, {}), "3")
        self.assertEqual(estimate_reading_time("word " * 600, {"reading_time": "9"}), "9")


if __name__ == "__main__":
    unittest.main()
