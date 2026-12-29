"""Read-only titles from other configured Codex homes.

The RPC thread list is scoped to one home. These local index entries are
display hints only. They must never become an alternative action allowlist.
"""

from contextlib import closing
from pathlib import Path
import sqlite3
import time
import uuid


_RECENT = """
    SELECT id, substr(name, 1, 100), updated_at
      FROM threads
     WHERE creator_user_id = ? COLLATE BINARY
       AND creator_account_id = ? COLLATE BINARY
       AND archived = 0 AND attached_thread_parent_id IS NULL
       AND source IN ('cli', 'vscode', 'exec', 'appServer', 'app_server')
       AND model_provider = 'openai'
     ORDER BY updated_at DESC, id
     LIMIT 60
"""


def _entries(home, identity):
    # Only query the locally tested schema. Do not walk the user's filesystem,
    # open a rollout, or create a database when the index is unavailable.
    index = Path(home) / "state_5.sqlite"
    try:
        if not index.is_absolute() or index.is_symlink() or not index.is_file():
            return []
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            deadline = time.monotonic() + 0.1
            db.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
            return db.execute(_RECENT, identity).fetchall()
    except (OSError, sqlite3.Error, UnicodeError):
        # An old, changing or locked index must not break normal monitoring.
        return []


def other_history(homes, identity, listed):
    """Only the verified login's own named sessions, with native rows preferred."""
    if (not isinstance(identity, (tuple, list)) or len(identity) != 2
            or not all(isinstance(value, str) and value.strip() for value in identity)):
        return []
    recent = {}
    for home in homes:
        for tid, name, updated in _entries(home, identity):
            if not isinstance(tid, str) or tid in listed or type(updated) is not int:
                continue
            try:
                if str(uuid.UUID(tid)) != tid:
                    continue
            except ValueError:
                continue
            if tid in recent and recent[tid]["updatedAt"] >= updated:
                continue
            label = " ".join(name.split()) if isinstance(name, str) else ""
            recent[tid] = dict(id=tid, name=label or "Session " + tid[-8:], updatedAt=updated)
    return sorted(recent.values(), key=lambda row: row["updatedAt"], reverse=True)[:60]
