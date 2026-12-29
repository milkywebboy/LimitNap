"""Claude display cache tests. No access to real homes, models or credentials."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from limitnap import claude


NOW = 1_800_000_000


class ClaudeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "example Claude config"
        self.payload = {
            "session_id": "not-for-storage",
            "transcript_path": "/never/read/this",
            "rate_limits": {
                "five_hour": {"used_percentage": 0, "resets_at": NOW + 90},
                "seven_day": {"used_percentage": 68.1, "resets_at": NOW + 7200},
                "spend_limit": {"used_usd": 123.45},
            },
        }
        clock = patch("time.time", return_value=NOW)
        self.now = clock.start()
        self.addCleanup(clock.stop)

    def read(self):
        return claude.read_usage(self.home, self.root)

    def test_account_isolation_and_minimal_cache(self):
        self.assertEqual(self.read()["error"], "claude-no-usage")
        claude.record_usage(self.home, self.payload, self.root)
        self.assertEqual(self.read(), dict(checked=NOW, error=None, windows=[
            dict(usedPercent=0, resetsAt=NOW + 90, windowDurationMins=300),
            dict(usedPercent=68.1, resetsAt=NOW + 7200, windowDurationMins=10080),
        ]))
        self.assertFalse(self.home.exists())
        self.assertFalse(claude.read_usage(self.root / "other", self.root)["windows"])
        entry, = (self.root / "claude").glob("*.json")
        self.assertEqual(entry.stat().st_mode & 0o777, 0o600)
        data = json.loads(entry.read_bytes())
        self.assertEqual(set(data), {"checked", "limits"})
        self.assertEqual(set(data["limits"]), {"five_hour", "seven_day"})
        entry.write_text("corrupt")
        self.assertEqual(self.read()["error"], "claude-no-usage")

    def test_expired_missing_and_stale_windows(self):
        claude.record_usage(self.home, self.payload, self.root)
        self.now.return_value = NOW + 90
        self.assertEqual([w["windowDurationMins"] for w in self.read()["windows"]], [10080])
        self.now.return_value = NOW + 901
        self.assertEqual(self.read()["error"], "claude-stale")
        self.assertFalse(self.read()["windows"])
        claude.record_usage(self.home, {}, self.root)
        self.assertEqual(self.read()["error"], "claude-no-usage")

    def test_invalid_fields_are_never_forwarded(self):
        for value in (True, -1, 109, 1e300, "30%", float("nan"), None):
            with self.subTest(value=value):
                self.payload["rate_limits"]["five_hour"]["used_percentage"] = value
                self.payload["rate_limits"]["seven_day"]["resets_at"] = value
                claude.record_usage(self.home, self.payload, self.root)
                self.assertFalse(self.read()["windows"])

    def test_status_line_uses_config_dir_and_prints_only_numeric_summary(self):
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(self.payload).encode()))
        with patch.dict(os.environ, {"HOME": str(self.root), "CLAUDE_CONFIG_DIR": str(self.home)}), \
                patch("sys.stdin", stdin), patch("sys.stdout", new_callable=io.StringIO) as stdout:
            self.assertEqual(claude.main(), 0)
            self.assertEqual(stdout.getvalue(), "5h 0% | 7d 68%\n")
            self.assertEqual(len(claude.read_usage(self.home)["windows"]), 2)
            self.assertFalse(claude.read_usage(self.root / ".claude")["windows"])


if __name__ == "__main__":
    unittest.main()
