"""Unit tests for scripts.update_fpl."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from scripts import update_fpl


class TestUpdateFpl(unittest.TestCase):
    def test_validate_api_url_restricts_scheme_and_host(self):
        self.assertEqual(
            update_fpl._validate_api_url("https://fantasy.premierleague.com/api/bootstrap-static/"),
            "https://fantasy.premierleague.com/api/bootstrap-static/",
        )
        for bad in (
            "http://fantasy.premierleague.com/api/bootstrap-static/",
            "https://evil.example/api/bootstrap-static/",
            "file:///etc/passwd",
            "https://user:pass@fantasy.premierleague.com/api/",
        ):
            with self.assertRaises(ValueError):
                update_fpl._validate_api_url(bad)

    def test_redirect_handler_blocks_downgrade_and_offhost(self):
        import urllib.request

        handler = update_fpl._RestrictedRedirectHandler()
        req = urllib.request.Request("https://fantasy.premierleague.com/api/bootstrap-static/")
        with self.assertRaises(ValueError):
            handler.redirect_request(req, None, 302, "Found", {}, "http://fantasy.premierleague.com/api/")
        with self.assertRaises(ValueError):
            handler.redirect_request(req, None, 302, "Found", {}, "https://evil.example/api/")

    def test_get_team_id_validation(self):
        self.assertEqual(update_fpl.get_team_id("12345"), 12345)
        for bad in ("0", "-5", "abc", ""):
            with self.assertRaises(ValueError):
                update_fpl.get_team_id(bad)

    def test_compute_fpl_data_clamps_score(self):
        now = datetime(2026, 11, 10, 13, 50, 19, tzinfo=timezone.utc)
        history = {"current": [{"event": 10, "points": 64, "overall_rank": 282720}]}
        bootstrap = {"events": [{"id": 10, "average_entry_score": 55}]}
        data = update_fpl.compute_fpl_data(history, bootstrap, now=now)
        self.assertEqual(
            data,
            {
                "score": 0.36,
                "event": 10,
                "points": 64,
                "average": 55,
                "overall_rank": 282720,
                "updated": "2026-11-10T13:50:19+00:00",
            },
        )

        # Clamping upper/lower bounds
        high = update_fpl.compute_fpl_data(
            {"current": [{"event": 10, "points": 200, "overall_rank": 1}]},
            bootstrap,
            now=now,
        )
        self.assertEqual(high["score"], 1.0)
        low = update_fpl.compute_fpl_data(
            {"current": [{"event": 10, "points": 0, "overall_rank": 9999999}]},
            bootstrap,
            now=now,
        )
        self.assertEqual(low["score"], -1.0)

    def test_compute_fpl_data_empty_history(self):
        now = datetime(2026, 8, 1, 0, 0, 0, tzinfo=timezone.utc)
        data = update_fpl.compute_fpl_data({"current": []}, {"events": []}, now=now)
        self.assertEqual(data["score"], 0.0)
        self.assertIsNone(data["event"])
        self.assertIsNone(data["points"])

    def test_compute_fpl_data_rejects_malformed_payload(self):
        with self.assertRaises(ValueError):
            update_fpl.compute_fpl_data({"current": [{"event": "bad", "points": 50}]}, {"events": []})
        with self.assertRaises(ValueError):
            update_fpl.compute_fpl_data({"current": [{"event": 1, "points": None}]}, {"events": []})
        with self.assertRaises(ValueError):
            update_fpl.compute_fpl_data([], {"events": []})

    def test_write_json_atomic_and_main_mocked(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = os.path.join(tmpdir, "fpl.json")
            with mock.patch.object(
                update_fpl,
                "fetch_json",
                side_effect=[
                    {"current": [{"event": 12, "points": 70, "overall_rank": 100000}]},
                    {"events": [{"id": 12, "average_entry_score": 45}]},
                ],
            ):
                rc = update_fpl.main(out_path=out_file)
            self.assertEqual(rc, 0)
            with open(out_file, "r", encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved["score"], 1.0)
            self.assertEqual(saved["event"], 12)


if __name__ == "__main__":
    unittest.main()
