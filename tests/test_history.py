"""Cross-home discovery with temporary Codex indexes and no real accounts."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from limitnap import engine
from test_engine import FakeCodex


class EmptyHome(FakeCodex):
    listed = None

    def call(self, method, params=None, timeout=12):
        reply = super().call(method, params, timeout)
        if method == "thread/list":
            reply["data"] = [dict(reply["data"][0], id=self.listed)] if self.listed else []
        return reply


class HistoryTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.store = engine.Store(root)
        self.source, self.target = FakeCodex("first"), EmptyHome("second")
        self.clients, profiles = {}, []
        for key, client in (("default", self.source), ("other", self.target)):
            home = root / key
            home.mkdir()
            self.clients[str(home)] = client
            profiles.append(engine.profile(key, home, key))
        self.store.save({"version": 1, "profiles": profiles})
        self.db = sqlite3.connect(root / "default" / "state_5.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE threads (
            id TEXT PRIMARY KEY, name TEXT, updated_at INTEGER,
            creator_user_id TEXT, creator_account_id TEXT, source TEXT,
            model_provider TEXT, attached_thread_parent_id TEXT, archived INTEGER,
            title TEXT DEFAULT 'PRIVATE', first_user_message TEXT DEFAULT 'PRIVATE',
            preview TEXT DEFAULT 'PRIVATE')""")

    def add(self, **fields):
        row = dict(id=str(uuid4()), name="Earlier task", updated_at=1800000000,
                   creator_user_id=self.target.user, creator_account_id=self.target.account,
                   source="vscode", model_provider="openai", attached_thread_parent_id=None,
                   archived=0)
        row.update(fields)
        with self.db:
            self.db.execute("""INSERT INTO threads
                (id, name, updated_at, creator_user_id, creator_account_id, source,
                 model_provider, attached_thread_parent_id, archived)
                VALUES (:id, :name, :updated_at, :creator_user_id, :creator_account_id,
                        :source, :model_provider, :attached_thread_parent_id, :archived)""", row)
        return row["id"]

    def command(self, op="status", **fields):
        result = engine.run(dict(op=op, profile="other", **fields),
                            self.store, self.clients.__getitem__)
        self.assertFalse(result["profiles"][0].get("history"))
        return result["profiles"][1]

    def test_empty_home_recovers_only_own_top_level_history(self):
        tid = self.add()
        self.add(creator_user_id=self.source.user)
        self.add(creator_account_id=self.source.account)
        self.add(creator_user_id=self.source.user, creator_account_id=self.source.account)
        self.add(archived=1)
        self.add(model_provider="other")
        self.add(id="malformed-id")
        self.add(source='{"subagent":{"thread_spawn":{}}}')
        self.add(attached_thread_parent_id=tid)
        card = self.command()
        self.assertEqual(card["sessions"], [])
        self.assertEqual(card["history"], [
            dict(id=tid, name="Earlier task", updatedAt=1800000000)])
        self.assertNotIn("Earlier task", self.store.path.read_text())
        self.assertNotIn(tid, self.store.path.read_text())

    def test_local_session_wins_and_prompts_are_never_titles(self):
        self.target.listed = self.add()
        other = self.add(name=None)
        card = self.command()
        self.assertEqual([r["id"] for r in card["sessions"]], [self.target.listed])
        self.assertEqual([r["id"] for r in card["history"]], [other])
        self.assertNotIn("PRIVATE", json.dumps(card))

    def test_unverified_target_and_missing_schema_fail_closed(self):
        self.add()
        self.assertTrue(self.command().get("history"))
        self.target.user = "changed"
        self.assertFalse(self.command().get("history"))
        self.target.user = "user-second"
        self.db.execute("BEGIN EXCLUSIVE")
        try:
            self.assertFalse(self.command().get("history"))
        finally:
            self.db.rollback()
        self.db.execute("DROP TABLE threads")
        card = self.command()
        self.assertFalse(card.get("history"))
        self.assertIsNone(card["error"])

    def test_forged_watch_cannot_turn_history_into_an_action(self):
        tid = self.add()
        self.assertTrue(self.command("settings", enabled=True).get("history"))
        self.assertEqual(self.command("watch", thread=tid)["error"], "not-listed")
        self.assertEqual(self.command("stop", thread=tid)["error"], "read-only")
        with self.assertRaisesRegex(engine.StateError, "not-listed"):
            self.command("prompt", thread=tid, text="Unsent")
        self.assertEqual(self.command("poll")["sessions"], [])
        self.assertNotIn(tid, self.store.path.read_text())
        self.assertEqual(self.target.effects + self.source.effects, [])
