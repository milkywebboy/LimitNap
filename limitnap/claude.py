"""Opt-in, display-only Claude Code statusLine adapter.

As a command, accept Claude Code's JSON on stdin. Only the two subscription
percentages and reset times enter LimitNap's cache. No Claude files are read.
See https://code.claude.com/docs/en/statusline for the statusLine schema.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time


_WINDOWS = (("five_hour", 300), ("seven_day", 10080))
_MAX_AGE = 15 * 60


def _path(home, root):
    if root is None:
        root = Path.home() / "Library/Application Support/LimitNap"
    key = hashlib.sha256(os.fsencode(Path(home).expanduser().resolve())).hexdigest()
    return Path(root) / "claude" / (key + ".json")


def _limits(source, now):
    # Each usage window may be absent, independently of the other one.
    out = {}
    for key, _ in _WINDOWS:
        window = source.get(key) if isinstance(source, dict) else None
        if not isinstance(window, dict):
            continue
        used, reset = window.get("used_percentage"), window.get("resets_at")
        if (type(used) in (int, float) and 0 <= used <= 100
                and type(reset) in (int, float) and now < reset < 253402300800):
            out[key] = {"used_percentage": used, "resets_at": reset}
    return out


def record_usage(home, payload, root=None):
    """Atomically replace the previous reading, even when limits are absent."""
    now = int(time.time())
    limits = _limits(payload.get("rate_limits"), now)
    path = _path(home, root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        json.dump({"checked": now, "limits": limits}, tmp, allow_nan=False)
    os.replace(tmp.name, path)
    return limits


def read_usage(home, root=None):
    """Read only LimitNap's sanitized cache for this CLAUDE_CONFIG_DIR."""
    empty = {"windows": [], "checked": None, "error": "claude-no-usage"}
    try:
        path = _path(home, root)
        if not path.is_file() or path.is_symlink():
            return empty
        with path.open("rb") as fp:
            snapshot = json.loads(fp.read(4096))
        checked = snapshot.get("checked") if isinstance(snapshot, dict) else None
        now = int(time.time())
        if type(checked) is not int or checked <= 0 or checked > now:
            return empty
        if now - checked > _MAX_AGE:
            return dict(empty, checked=checked, error="claude-stale")
        limits = _limits(snapshot.get("limits"), now)
    except (OSError, ValueError, RuntimeError):
        return empty
    windows = [dict(windowDurationMins=minutes, usedPercent=limits[key]["used_percentage"],
                    resetsAt=limits[key]["resets_at"])
               for key, minutes in _WINDOWS if key in limits]
    return dict(windows=windows, checked=checked, error=None if windows else "claude-no-usage")


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read(2 * 1024 * 1024))
        if not isinstance(payload, dict):
            return 1
        home = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
        limits = record_usage(home, payload)
        pieces = [f"{label} {limits[key]['used_percentage']:.0f}%"
                  for key, label in (("five_hour", "5h"), ("seven_day", "7d")) if key in limits]
        print(" | ".join(pieces) or "Claude Code")
        return 0
    except (OSError, ValueError, RuntimeError):
        return 1  # Never echo malformed status data or environment details.


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
