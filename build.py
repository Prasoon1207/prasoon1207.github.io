#!/usr/bin/env python3
"""CLI entrypoint for building prasoon1207.github.io."""

import os
import sys

# Ensure repository root is importable regardless of current working directory
_ROOT_DIR = os.path.abspath(os.path.dirname(__file__))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from scripts.sitegen import BASE_DIR, build_site  # noqa: E402

__all__ = ["BASE_DIR", "build_site"]


if __name__ == "__main__":
    build_site()
