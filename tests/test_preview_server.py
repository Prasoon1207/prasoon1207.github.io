"""Unit tests for scripts.preview_server security and static serving."""

import io
import os
import tempfile
import unittest
from unittest import mock

from scripts import preview_server


class _FakeSocket:
    def __init__(self, request_bytes: bytes):
        self._rfile = io.BytesIO(request_bytes)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    @property
    def response_bytes(self) -> bytes:
        return self._wfile.getvalue()


def _dispatch_request(base_dir: str, path: str) -> bytes:
    raw_req = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode("ascii")
    sock = _FakeSocket(raw_req)
    server = mock.MagicMock()
    server.server_name = "127.0.0.1"
    server.server_port = 8000

    class _SilentHandler(preview_server.NoCacheAutoRebuildHandler):
        def log_message(self, format, *args):
            pass

    _SilentHandler(sock, ("127.0.0.1", 54321), server, directory=base_dir)
    return sock.response_bytes


class TestPreviewServerPathChecks(unittest.TestCase):
    def test_blocks_hidden_files_and_traversal(self):
        for path in (
            "/.git/HEAD",
            "/.git/config",
            "/.github/workflows/update-fpl.yml",
            "/post/..%2f.git/HEAD",
            "/../etc/passwd",
            "/%2e%2e/secret",
            "/foo\\bar",
            "/index.html%00.txt",
        ):
            self.assertTrue(
                preview_server.is_blocked_request_path(path),
                f"Expected {path!r} to be blocked",
            )

    def test_allows_normal_site_paths(self):
        for path in (
            "/",
            "/index.html",
            "/fpl.json?v=1",
            "/post/2026-09-21-multi-agent-systems.html",
            "/hat_xlt/figures/profiles/eclektic__3-flash.png",
        ):
            self.assertFalse(
                preview_server.is_blocked_request_path(path),
                f"Expected {path!r} to be allowed",
            )


class TestPreviewServerSecurity(unittest.TestCase):
    def test_bind_host_is_loopback_and_port_validation(self):
        self.assertEqual(preview_server.BIND_HOST, "127.0.0.1")
        self.assertEqual(preview_server.parse_port("8000"), 8000)
        with self.assertRaises(Exception):
            preview_server.parse_port("80")
        with self.assertRaises(Exception):
            preview_server.parse_port("70000")
        with self.assertRaises(ValueError):
            preview_server.create_server(80)

    def test_create_server_passes_loopback_address(self):
        with mock.patch.object(preview_server, "LocalPreviewServer") as mock_srv:
            preview_server.create_server(8080, base_dir="/tmp")
            args, _ = mock_srv.call_args
            self.assertEqual(args[0], ("127.0.0.1", 8080))

    def test_handler_serves_normal_files_with_security_headers_and_blocks_dotfiles_and_symlinks(self):
        with tempfile.TemporaryDirectory() as outer_dir:
            site_dir = os.path.join(outer_dir, "site")
            os.makedirs(os.path.join(site_dir, ".git"))
            with open(os.path.join(site_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<h1>Hello</h1>")
            with open(os.path.join(site_dir, ".git", "HEAD"), "w", encoding="utf-8") as f:
                f.write("ref: refs/heads/main\n")

            secret_path = os.path.join(outer_dir, "secret.txt")
            with open(secret_path, "w", encoding="utf-8") as f:
                f.write("top-secret")
            os.symlink(secret_path, os.path.join(site_dir, "escape.txt"))

            ok_resp = _dispatch_request(site_dir, "/index.html").decode("utf-8", errors="replace")
            self.assertIn("200 OK", ok_resp)
            self.assertIn("<h1>Hello</h1>", ok_resp)
            self.assertIn("Cache-Control: no-cache, no-store, must-revalidate, max-age=0", ok_resp)
            self.assertIn("X-Content-Type-Options: nosniff", ok_resp)
            self.assertIn("Referrer-Policy: no-referrer", ok_resp)

            git_resp = _dispatch_request(site_dir, "/.git/HEAD").decode("utf-8", errors="replace")
            self.assertIn("404", git_resp)
            self.assertNotIn("refs/heads/main", git_resp)

            symlink_resp = _dispatch_request(site_dir, "/escape.txt").decode("utf-8", errors="replace")
            self.assertIn("404", symlink_resp)
            self.assertNotIn("top-secret", symlink_resp)


if __name__ == "__main__":
    unittest.main()
