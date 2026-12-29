"""Cross-home discovery and watch routing using temporary Codex indexes."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from limitnap import engine
from test_engine import FakeCodex


class IndexedHome(FakeCodex):
    """Expose the fake server's 'work' thread under a chosen local UUID."""
    listed = None

    def call(self, method, params=None, timeout=12):
        if params and "threadId" in params:
            assert self.listed and params["threadId"] == self.listed
            params = dict(params, threadId="work")
        reply = super().call(method, params, timeout)
        if method == "thread/list":
            visible = self.listed and self.listed in params.get("includedThreadIds", [self.listed])
            reply["data"] = [dict(reply["data"][0], id=self.listed)] if visible else []
        if "thread" in reply:
            reply["thread"]["id"] = self.listed
        return reply


class HistoryTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.store = engine.Store(root)
        self.source, self.target = IndexedHome("first"), IndexedHome("second")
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

    def watch_history(self):
        tid = self.add()
        self.assertEqual(self.command()["history"][0]["id"], tid)
        card = self.command("watch-history", thread=tid, sourceProfile="default")
        self.assertFalse(card.get("history"))
        row, = card["sessions"]
        self.assertTrue(row["watched"])
        self.assertEqual((row["id"], row["sourceProfile"], row["sourceLabel"]),
                         (tid, "default", "default"))
        return tid

    def connect_source(self, tid):
        self.source.user, self.source.account = self.target.user, self.target.account
        self.source.listed = tid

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
            dict(id=tid, name="Earlier task", updatedAt=1800000000,
                 sourceProfile="default", sourceLabel="default")])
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

    def test_plain_watch_cannot_turn_history_into_an_action(self):
        tid = self.add()
        self.assertTrue(self.command("settings", enabled=True).get("history"))
        self.assertEqual(self.command("watch", thread=tid)["error"], "not-listed")
        self.assertEqual(self.command("stop", thread=tid)["error"], "read-only")
        with self.assertRaisesRegex(engine.StateError, "not-listed"):
            self.command("prompt", thread=tid, text="Unsent")
        self.assertEqual(self.command("poll")["sessions"], [])
        self.assertNotIn(tid, self.store.path.read_text())
        self.assertEqual(self.target.effects + self.source.effects, [])

    def test_registration_requires_exact_source_and_ownership(self):
        tid = self.add()
        foreign = self.add(creator_account_id=self.source.account)
        self.command("settings", enabled=True)
        for thread, source in [(tid, "other"), (tid, "missing"), (foreign, "default")]:
            with self.subTest(thread=thread, source=source):
                card = self.command("watch-history", thread=thread, sourceProfile=source)
                self.assertEqual(card["error"], "not-listed")
                self.assertEqual(self.command("poll")["sessions"], [])
        self.assertEqual(self.target.effects + self.source.effects, [])

    def test_pending_watch_survives_restart_and_can_be_removed(self):
        tid = self.watch_history()
        self.command("settings", enabled=True)
        self.store = engine.Store(self.store.root)
        row, = self.command("poll")["sessions"]
        self.assertEqual(row["reason"], "source-account")
        self.assertFalse(row["pending"])
        self.command("unwatch", thread=tid)
        self.connect_source(tid)
        card = self.command("poll")
        self.assertEqual(card["sessions"], [])
        self.assertEqual([r["id"] for r in card["history"]], [tid])
        self.assertEqual(self.target.effects + self.source.effects, [])

    def test_source_profile_is_protected_until_unwatched(self):
        # Use the removable profile as the source for this test.
        with self.store.locked() as state:
            state["profiles"][0]["id"] = "source"
            state["profiles"][1]["id"] = "default"
            self.store.save(state)

        def run(op, profile, **fields):
            return engine.run(dict(op=op, profile=profile, **fields),
                              self.store, self.clients.__getitem__)

        tid = self.add()
        run("status", "default")
        run("watch-history", "default", thread=tid, sourceProfile="source")
        for op in ("remove", "rebind"):
            with self.assertRaisesRegex(engine.StateError, "source-in-use"):
                run(op, "source")
        run("unwatch", "default", thread=tid)
        result = run("remove", "source")
        self.assertEqual([p["id"] for p in result["profiles"]], ["default"])
        self.assertEqual(self.source.effects + self.target.effects, [])

    def test_owner_policy_and_prompt_apply_to_the_source_only(self):
        tid = self.watch_history()
        self.command("prompt", thread=tid, text="Check the build")
        self.connect_source(tid)
        self.command("poll")  # Owner's Auto is off.
        self.command("settings", enabled=True, threshold=97)
        self.command("poll")  # Source's own default threshold is only 95%.
        self.assertEqual(self.target.effects + self.source.effects, [])
        self.source.usage = self.target.usage = 97
        reset = self.source.reset
        with patch("time.time", return_value=reset - 120):
            self.assertTrue(self.command("poll")["sessions"][0]["pending"])
            self.command("poll")
        self.assertEqual(self.source.effects, ["turn/interrupt"])
        self.source.usage = self.target.usage = 1
        self.source.reset = self.target.reset = reset + 604800
        self.store = engine.Store(self.store.root)
        with patch("time.time", return_value=reset + 1):
            self.source.account = "wrong-workspace"
            self.command("poll")
            self.assertEqual(self.source.effects, ["turn/interrupt"])
            self.connect_source(tid)
            self.command("poll")
            row, = self.command("poll")["sessions"]
        self.assertFalse(row["pending"])
        self.assertFalse(row.get("resumePrompt"))
        self.assertEqual(self.source.effects, ["turn/interrupt", "thread/resume", "turn/start"])
        self.assertEqual(len(self.source.messages), 1)
        self.assertIn("Check the build", self.source.messages[0])
        self.assertEqual(self.target.effects, [])

    def test_missing_private_or_wrong_login_source_never_controls_a_turn(self):
        tid = self.watch_history()
        self.command("settings", enabled=True)
        self.connect_source(tid)
        self.source.listed = None
        self.command("poll")
        self.source.listed = tid
        self.source.live = False
        self.command("poll")
        self.source.live = True
        self.source.user = "wrong-user"
        self.command("poll")
        self.connect_source(tid)
        self.target.user = "owner-changed"
        self.command("poll")
        self.assertEqual(self.source.effects + self.target.effects, [])

    def test_later_local_copy_does_not_redirect_watch(self):
        tid = self.watch_history()
        self.command("settings", enabled=True)
        self.target.listed = tid
        self.command("poll")
        self.assertEqual(self.target.effects + self.source.effects, [])

    def test_duplicate_owner_cannot_double_watch_source_thread(self):
        tid = self.watch_history()
        home = self.store.root / "sibling"
        home.mkdir()
        self.clients[str(home)] = IndexedHome("second")
        with self.store.locked() as state:
            state["profiles"].append(engine.profile("sibling", home, "Alternative"))
            self.store.save(state)
        result = engine.run(dict(op="watch-history", profile="sibling", thread=tid,
                                 sourceProfile="default"), self.store, self.clients.__getitem__)
        self.assertEqual(result["profiles"][2]["error"], "source-conflict")
        self.assertEqual(result["profiles"][2]["sessions"], [])

    def test_creator_change_at_dispatch_cancels_the_action(self):
        tid = self.watch_history()
        self.connect_source(tid)
        self.command("settings", enabled=True)
        def change():
            with self.db:
                self.db.execute("UPDATE threads SET creator_user_id='changed'")
        self.source.on_recheck = change
        self.command("poll")
        self.assertEqual(self.source.effects + self.target.effects, [])

    def test_manual_stop_only_interrupts_the_verified_source_and_disarms(self):
        tid = self.watch_history()
        self.connect_source(tid)
        self.command("settings", enabled=True)
        self.assertEqual(self.command("stop", thread=tid)["sessions"], [])
        self.command("poll")
        self.assertEqual(self.source.effects, ["turn/interrupt"])
        self.assertEqual(self.target.effects, [])

    def test_owner_switch_during_source_inspection_blocks_interrupt(self):
        tid = self.watch_history()
        self.connect_source(tid)
        self.command("settings", enabled=True)
        self.source.on_recheck = lambda: setattr(self.target, "account", "new-workspace")
        self.command("poll")
        self.assertEqual(self.source.effects + self.target.effects, [])

    def test_recheck_local_creator_and_archive_before_control(self):
        tid = self.watch_history()
        self.command("settings", enabled=True)
        self.connect_source(tid)
        for creator, archived in [("someone-else", 0), (self.target.user, 1)]:
            with self.db:
                self.db.execute("UPDATE threads SET creator_user_id=?, archived=?",
                                (creator, archived))
            self.command("poll")
            self.assertEqual(self.source.effects + self.target.effects, [])
