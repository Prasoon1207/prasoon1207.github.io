#!/usr/bin/env python3
"""Fetch FPL results for my team and write a mood score to fpl.json.

The score is in [-1, 1]: latest gameweek points compared against the
global average for that gameweek, scaled by 25 points. The website
tints its background green (doing well) or red (doing badly) with it.
"""

import json
import math
import os
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, Optional

DEFAULT_TEAM_ID = 2673685
ALLOWED_HOST = "fantasy.premierleague.com"
BASE_URL = f"https://{ALLOWED_HOST}/api"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB cap for bootstrap-static
DEFAULT_TIMEOUT = 30
OUT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fpl.json")


def _validate_api_url(url: str) -> str:
    """Ensure only HTTPS requests to the official FPL API host are permitted."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != ALLOWED_HOST or parsed.username or parsed.password:
        raise ValueError(f"Disallowed FPL API URL: {url!r}")
    return url


class _RestrictedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject any HTTP redirect that leaves HTTPS or the official FPL host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_api_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def get_team_id(raw_value: Optional[str] = None) -> int:
    """Resolve and validate the numeric FPL team ID."""
    candidate = raw_value if raw_value is not None else os.environ.get("FPL_TEAM_ID", str(DEFAULT_TEAM_ID))
    try:
        team_id = int(candidate)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid FPL team ID: {candidate!r}") from exc
    if team_id <= 0:
        raise ValueError(f"FPL team ID must be positive, got {team_id}")
    return team_id


def fetch_json(url: str, timeout: int = DEFAULT_TIMEOUT, max_bytes: int = MAX_RESPONSE_BYTES) -> Any:
    """Fetch and parse a bounded JSON response from the official FPL API."""
    _validate_api_url(url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "prasoon1207-blog-fpl-updater/1.0",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(_RestrictedRedirectHandler())
    with opener.open(req, timeout=timeout) as response:
        status = getattr(response, "status", response.getcode())
        if status != 200:
            raise ValueError(f"Unexpected HTTP status {status} from {url}")
        raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError(f"Response from {url} exceeded {max_bytes} bytes")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON payload from {url}: {exc}") from exc


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def compute_fpl_data(
    history: Any,
    bootstrap: Any,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Validate API payloads and compute the fpl.json document."""
    if not isinstance(history, dict):
        raise ValueError("FPL history payload must be a JSON object")
    if not isinstance(bootstrap, dict):
        raise ValueError("FPL bootstrap-static payload must be a JSON object")

    events = bootstrap.get("events")
    if not isinstance(events, list):
        raise ValueError("FPL bootstrap-static payload missing 'events' list")

    current = history.get("current")
    if current is None:
        current = []
    if not isinstance(current, list):
        raise ValueError("FPL history 'current' field must be a list")

    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    data: Dict[str, Any] = {
        "score": 0.0,
        "event": None,
        "points": None,
        "average": None,
        "overall_rank": None,
        "updated": timestamp,
    }

    if current:
        gw = current[-1]
        if not isinstance(gw, dict):
            raise ValueError("Latest gameweek entry must be a JSON object")

        event_id = gw.get("event")
        points = gw.get("points")
        if not _is_int(event_id) or not _is_finite_number(points):
            raise ValueError("Latest gameweek entry missing valid 'event' or 'points'")

        avg_val: Optional[Any] = None
        for event in events:
            if isinstance(event, dict) and event.get("id") == event_id:
                avg_val = event.get("average_entry_score")
                break

        avg = avg_val if _is_finite_number(avg_val) and avg_val > 0 else 0
        if avg:
            data["score"] = round(max(-1.0, min(1.0, (points - avg) / 25.0)), 3)

        overall_rank = gw.get("overall_rank")
        data["event"] = event_id
        data["points"] = points
        data["average"] = avg
        data["overall_rank"] = overall_rank if _is_int(overall_rank) else None

    return data


def write_json_atomic(filepath: str, data: Dict[str, Any]) -> None:
    """Atomically write formatted JSON to disk."""
    parent = os.path.dirname(os.path.abspath(filepath))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".fpl-", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, filepath)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def main(out_path: str = OUT_PATH) -> int:
    try:
        team_id = get_team_id()
        history = fetch_json(f"{BASE_URL}/entry/{team_id}/history/")
        bootstrap = fetch_json(f"{BASE_URL}/bootstrap-static/")
        data = compute_fpl_data(history, bootstrap)
        write_json_atomic(out_path, data)
        print(f"Wrote {out_path}: {data}")
        return 0
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        print(f"Error updating FPL mood data: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
