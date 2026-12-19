#!/usr/bin/env python3
"""Localhost-only auto-rebuilding preview server for prasoon1207.github.io."""

import argparse
import functools
import http.server
import os
import sys
import threading
import time
import urllib.parse
from typing import Dict

DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
if DIR not in sys.path:
    sys.path.insert(0, DIR)

from build import BASE_DIR, build_site  # noqa: E402

BIND_HOST = "127.0.0.1"
_BUILD_LOCK = threading.Lock()


def is_blocked_request_path(raw_path: str) -> bool:
    """Return True if the request path targets hidden files/dirs or traversal."""
    url_path = urllib.parse.urlsplit(raw_path).path
    decoded = urllib.parse.unquote(url_path)
    if "\x00" in decoded or "\\" in decoded:
        return True
    for segment in decoded.split("/"):
        if segment.startswith("."):
            return True
    return False


def is_within_directory(base_dir: str, target_path: str) -> bool:
    """Verify target_path resolves strictly inside base_dir (symlink-safe)."""
    real_base = os.path.realpath(base_dir)
    real_target = os.path.realpath(target_path)
    return real_target == real_base or real_target.startswith(real_base + os.sep)


class NoCacheAutoRebuildHandler(http.server.SimpleHTTPRequestHandler):
    """Static file handler that disables caching and blocks dotfiles/traversal."""

    def send_head(self):
        if is_blocked_request_path(self.path):
            self.send_error(404, "File not found")
            return None
        fs_path = self.translate_path(self.path)
        if not is_within_directory(self.directory, fs_path):
            self.send_error(404, "File not found")
            return None
        return super().send_head()

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()


class LocalPreviewServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True


def get_watched_mtimes(base_dir: str = BASE_DIR) -> Dict[str, float]:
    """Collect modification times for templates, posts, CSS/JS assets, and project pages."""
    mtimes: Dict[str, float] = {}
    watch_paths = []

    if os.path.isdir(base_dir):
        for entry in os.listdir(base_dir):
            if entry.startswith("."):
                continue
            if entry.endswith((".css", ".js")):
                full_path = os.path.join(base_dir, entry)
                if os.path.isfile(full_path):
                    watch_paths.append(full_path)

    for folder_name in ("content", "templates", "hat_xlt"):
        folder = os.path.join(base_dir, folder_name)
        if os.path.isdir(folder):
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for fname in files:
                    if not fname.startswith("."):
                        watch_paths.append(os.path.join(root, fname))

    for path in watch_paths:
        try:
            mtimes[path] = os.path.getmtime(path)
        except OSError:
            continue
    return mtimes


def _safe_build(base_dir: str = BASE_DIR) -> None:
    with _BUILD_LOCK:
        build_site(base_dir=base_dir)


def watch_and_rebuild(base_dir: str = BASE_DIR, interval: float = 0.5) -> None:
    """Poll watched source files and trigger rebuilds on change."""
    last_mtimes = get_watched_mtimes(base_dir)
    while True:
        time.sleep(interval)
        current_mtimes = get_watched_mtimes(base_dir)
        if current_mtimes != last_mtimes:
            print("\n🔄 Detected file changes! Automatically rebuilding site...", flush=True)
            try:
                _safe_build(base_dir)
                print("✅ Rebuild complete! Refresh your browser to see changes.\n", flush=True)
            except Exception as exc:
                print(f"⚠️ Rebuild error: {exc}", flush=True)
            last_mtimes = current_mtimes


def parse_port(value: str) -> int:
    """Validate CLI port argument (1024..65535)."""
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid port: {value!r}") from exc
    if not (1024 <= port <= 65535):
        raise argparse.ArgumentTypeError("Port must be an integer between 1024 and 65535.")
    return port


def create_server(port: int, base_dir: str = BASE_DIR) -> LocalPreviewServer:
    """Instantiate a localhost-only preview server rooted at base_dir."""
    if port != 0 and not (1024 <= port <= 65535):
        raise ValueError(f"Port must be 0 or between 1024 and 65535, got {port}")
    handler_cls = functools.partial(NoCacheAutoRebuildHandler, directory=os.path.abspath(base_dir))
    return LocalPreviewServer((BIND_HOST, port), handler_cls)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run local auto-rebuilding preview server.")
    parser.add_argument(
        "port",
        nargs="?",
        type=parse_port,
        default=8000,
        help="Local TCP port to bind on 127.0.0.1 (1024-65535, default: 8000)",
    )
    args = parser.parse_args(argv)

    _safe_build(BASE_DIR)

    watcher_thread = threading.Thread(target=watch_and_rebuild, args=(BASE_DIR,), daemon=True)
    watcher_thread.start()

    server = create_server(args.port, base_dir=BASE_DIR)
    print(f"🚀 Auto-rebuilding preview server running at http://{BIND_HOST}:{args.port}")
    print("👀 Watching content/, templates/, hat_xlt/, and root CSS/JS files for changes...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping preview server...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
