"""Identify local conversations in other configured Codex homes.

The index identifies their original location. Only the owning account's
verified, live Codex server can authorize an operation on a conversation.
"""

from contextlib import closing
from pathlib import Path
import sqlite3
import time
import uuid


_QUERY = """
    SELECT id, substr(name, 1, 100), updated_at
      FROM threads
     WHERE creator_user_id = ? COLLATE BINARY
       AND creator_account_id = ? COLLATE BINARY
       AND archived = 0 AND attached_thread_parent_id IS NULL
       AND source IN ('cli', 'vscode', 'exec', 'appServer', 'app_server')
       AND model_provider = 'openai'
"""


def _entries(home, identity, thread=None):
    if (not isinstance(identity, (tuple, list)) or len(identity) != 2
            or not all(isinstance(value, str) and value.strip() for value in identity)):
        return []
    # Look up a watch by ID, even after 60 newer conversations arrive.
    query, args = _QUERY, list(identity)
    if thread is not None:
        query += " AND id = ?"
        args.append(thread)
    else:
        query += " ORDER BY updated_at DESC, id LIMIT 60"
    index = Path(home) / "state_5.sqlite"
    try:
        if not index.is_absolute() or index.is_symlink() or not index.is_file():
            return []
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
            db.execute("PRAGMA trusted_schema = OFF")
            deadline = time.monotonic() + 0.1
            db.set_progress_handler(lambda: time.monotonic() > deadline, 1000)
            return db.execute(query, args).fetchall()
    except (OSError, sqlite3.Error, UnicodeError):
        return []


def _valid(tid):
    try:
        return isinstance(tid, str) and str(uuid.UUID(tid)) == tid
    except ValueError:
        return False


def owns_thread(source, identity, tid):
    """Recheck creator, workspace, visibility and exact ID at the original home."""
    return (_valid(tid) and any(row[0] == tid
                               for row in _entries(source["home"], identity, tid)))


def other_history(sources, identity, listed):
    """Identify a specific registered source for each candidate, preferring local rows."""
    recent = {}
    for source in sources:
        for tid, name, updated in _entries(source["home"], identity):
            if tid in listed or type(updated) is not int or not _valid(tid):
                continue
            if tid in recent and recent[tid]["updatedAt"] >= updated:
                continue
            label = " ".join(name.split()) if isinstance(name, str) else ""
            recent[tid] = dict(id=tid, name=label or "Session " + tid[-8:], updatedAt=updated,
                               sourceProfile=source["id"], sourceLabel=source["label"])
    return sorted(recent.values(), key=lambda row: row["updatedAt"], reverse=True)[:60]
