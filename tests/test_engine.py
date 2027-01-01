"""End-to-end tests of the local monitor, without credentials or a Codex process."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from limitnap import engine
from limitnap.rpc import RPCError, RPCRejected


class FakeCodex:
    """One app server per profile. IDs intentionally collide between servers."""

    def __init__(self, account):
        self.account = account
        self.user = "user-" + account
        self.live = True
        self.usage = 95
        self.reset = 2_000_000_000
        self.allowed = True
        self.status = "active"
        self.flags = []
        self.queue = []
        self.goal = None
        self.turn = {"id": "original", "status": "inProgress"}
        self.effects = []
        self.messages = []
        self.lose_ack = None
        self.on_recheck = None
        self.name = "Test task"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def call(self, method, params=None, timeout=12):
        if method == "account/read":
            return {"userId": self.user,
                    "account": {"type": "chatgpt", "email": "test@example.org"},
                    "workspaceRouting": {"chatgptAccountId": self.account}}
        if method == "account/rateLimits/read":
            window = {"usedPercent": self.usage, "windowDurationMins": 10080, "resetsAt": self.reset}
            return {"ordinaryUsageAllowed": self.allowed, "accountId": self.account,
                    "rateLimitsByLimitId": {"codex": {"limitId": "codex", "primary": window}}}
        row = {"id": "work", "name": self.name, "preview": "DO NOT SAVE",
               "modelProvider": "openai", "status": {"type": self.status, "activeFlags": self.flags}}
        if method == "thread/list":
            assert params["currentAccountOnly"] is True
            if params.get("includedThreadIds") and self.on_recheck:
                self.on_recheck()
            return {"data": [
                row, dict(row, id="child", parentThreadId="work"),
                dict(row, id="temp", ephemeral=True), dict(row, id="other", modelProvider="other"),
            ]}
        assert params["threadId"] == row["id"]
        if method == "thread/read":
            return {"thread": row}
        if method == "thread/turns/list":
            assert params["limit"] == 1 and params["sortDirection"] == "desc"
            return {"data": [dict(self.turn)]}
        if method == "thread/queue/list":
            return {"data": self.queue}
        if method == "thread/goal/get":
            return {"goal": self.goal}
        assert self.live, "no actions against a private server"
        self.effects.append(method)
        if method == "thread/resume":
            return {"thread": row}
        if method == "turn/interrupt":
            assert params["turnId"] == self.turn["id"]
            self.status = "idle"
            self.turn["status"] = "interrupted"
            result = {}
        elif method == "turn/start":
            assert len(params["input"]) == 1
            self.messages.append(params["input"][0]["text"])
            assert self.messages[-1].startswith(engine.CONTINUE)
            self.status = "active"
            self.turn = {"id": "next", "status": "inProgress"}
            result = {"turn": dict(self.turn)}
        else:
            raise AssertionError("Unexpected request: " + method)
        if method == self.lose_ack:
            raise RPCError("Connection closed before reply.")
        return result


class MonitorTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.store = engine.Store(root / "state")
        self.store.root.mkdir()
        self.a = FakeCodex("first")
        self.b = FakeCodex("second")
        self.homes = [root / "profile-a", root / "profile-b"]
        for path in self.homes:
            path.mkdir()
        self.clients = dict(zip(map(str, self.homes), [self.a, self.b]))
        self.store.save({"version": 1, "profiles": [engine.profile("default", self.homes[0], "A")]})
        self.now = self.a.reset - 120
        clock = patch.object(engine.time, "time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def command(self, op="poll", key="default", **args):
        return engine.run(dict(op=op, profile=key, **args), self.store, self.clients.__getitem__)

    def poll(self):
        return self.command()["profiles"][0]["sessions"][0]

    def enable(self, key="default"):
        self.command("watch", key, thread="work")
        self.command("settings", key, enabled=True)

    def recover(self):
        self.now = self.a.reset + 1
        self.a.usage = 1
        self.a.reset += 604800

    def test_both_watch_and_enable_required(self):
        self.command()
        self.command("settings", enabled=True)
        self.command()
        self.command("settings", enabled=False)
        self.command("watch", thread="work")
        self.command()
        self.command("settings", enabled=True)
        self.command("status")
        self.assertEqual(self.a.effects, [])
        self.assertEqual(self.poll()["reason"], "waiting-reset")
        self.assertEqual(self.a.effects, ["turn/interrupt"])
        self.command("unwatch", thread="work")
        self.recover()
        self.command()
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_account_isolation_and_single_resume(self):
        other = self.command("add", home=str(self.homes[1]), label="B")["selected"]
        self.enable()
        self.enable(other)
        self.command("settings", other, threshold=99)
        profiles = self.command()["profiles"]
        self.assertEqual(profiles[0]["sessions"][0]["eta"], self.a.reset)
        self.assertFalse(profiles[1]["sessions"][0]["pending"])
        self.recover()
        self.assertEqual(self.poll()["reason"], "resumed")
        self.command()
        self.assertEqual(self.a.effects, ["turn/interrupt", "thread/resume", "turn/start"])
        self.assertEqual(self.b.effects, [])
        self.b.usage = 100
        self.command()
        self.assertEqual(self.b.effects, ["turn/interrupt"])
        self.assertEqual(self.a.effects.count("turn/start"), 1)

    def test_detects_limit_failure_but_waits_for_service_permission(self):
        self.a.status = "notLoaded"
        self.a.turn = {"id": "original", "status": "failed",
                       "error": {"codexErrorInfo": "usageLimitExceeded"},
                       "completedAt": self.now - 60}
        self.a.usage = 100
        self.enable()
        self.assertTrue(self.poll()["pending"])
        self.recover()
        self.a.allowed = False
        self.assertTrue(self.poll()["pending"])
        self.assertEqual(self.a.effects, [])
        self.a.allowed = True
        self.assertEqual(self.poll()["reason"], "resumed")
        self.assertEqual(self.a.effects, ["thread/resume", "turn/start"])

    def test_read_only_and_disabled_cannot_run_pending_work(self):
        self.enable()
        self.a.live = False
        self.assertEqual(self.poll()["reason"], "read-only")
        self.assertEqual(self.a.effects, [])
        self.a.live = True
        self.poll()
        self.command("settings", enabled=False)
        self.recover()
        self.command()
        self.command("settings", enabled=True)
        self.a.live = False
        self.assertEqual(self.poll()["reason"], "read-only")
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_rejects_pending_consent_or_input_before_interrupt_and_resume(self):
        self.enable()
        for flag in ["waitingOnApproval", "waitingOnUserInput"]:
            self.a.flags = [flag]
            self.assertEqual(self.poll()["reason"], "pending-input")
        self.a.flags = []
        self.a.queue = [{"id": "pending"}]
        self.assertEqual(self.poll()["reason"], "pending-input")
        self.a.queue = []
        self.assertEqual(self.a.effects, [])
        self.poll()
        self.recover()
        self.a.queue = [{"id": "pending"}]
        self.assertEqual(self.poll()["reason"], "pending-input")
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_final_recheck_blocks_a_new_approval(self):
        self.enable()
        self.a.on_recheck = lambda: self.a.flags.append("waitingOnApproval")
        self.assertEqual(self.poll()["reason"], "state-changed")
        self.assertEqual(self.a.effects, [])

    def test_workspace_change_blocks_resume_and_rebind_forgets_old_watches(self):
        self.enable()
        self.poll()
        self.recover()
        self.a.account = "different-workspace"
        result = self.command()["profiles"][0]
        self.assertEqual(result["error"], "identity-mismatch")
        self.assertEqual(self.a.effects, ["turn/interrupt"])
        with self.assertRaises(engine.StateError):
            self.command("rebind")
        self.command("settings", enabled=False)
        sessions = self.command("rebind")["profiles"][0]["sessions"]
        self.assertFalse(sessions[0]["watched"])
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_login_change_during_initial_identity_read_is_not_saved(self):
        original = self.a.call

        def switch_after_first_read(method, params=None):
            response = original(method, params)
            if method == "account/read" and self.a.user == "user-first":
                self.a.user = "user-second"
                self.a.account = "second"
            return response

        with patch.object(self.a, "call", side_effect=switch_after_first_read):
            result = self.command()["profiles"][0]
        self.assertEqual(result["error"], "identity-mismatch")
        self.assertNotIn("identity", json.loads(self.store.path.read_text())["profiles"][0])
        self.assertIsNone(self.command("status")["profiles"][0]["error"])

    def test_account_routing_must_match_quota_account(self):
        original = self.a.call

        def mismatched_routing(method, params=None):
            response = original(method, params)
            if method == "account/read":
                response["workspaceRouting"] = {"chatgptAccountId": "different"}
            return response

        with patch.object(self.a, "call", side_effect=mismatched_routing):
            result = self.command()["profiles"][0]
        self.assertEqual(result["error"], "identity-mismatch")
        self.assertNotIn("identity", json.loads(self.store.path.read_text())["profiles"][0])

    def test_manual_continuation_drops_pending_job(self):
        self.enable()
        self.poll()
        self.recover()
        self.a.turn = {"id": "manual", "status": "completed"}
        self.assertFalse(self.poll()["pending"])
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_write_ahead_failure_prevents_interrupt(self):
        self.enable()
        real_save = self.store.save

        def fail_journal(data):
            if data["profiles"][0]["watches"]["work"].get("uncertain"):
                raise OSError("simulated disk full")
            real_save(data)

        with patch.object(self.store, "save", side_effect=fail_journal):
            self.assertEqual(self.command()["profiles"][0]["error"], "unavailable")
        self.assertEqual(self.a.effects, [])

    def test_lost_resume_ack_never_retries_after_restart(self):
        self.enable()
        self.poll()
        self.recover()
        self.a.lose_ack = "turn/start"
        self.assertEqual(self.poll()["reason"], "verify")
        self.store = engine.Store(self.store.root)
        self.a.usage = 100
        self.assertEqual(self.poll()["reason"], "verify")
        self.assertIsNone(self.poll()["reviewID"])
        self.assertEqual(self.a.effects.count("turn/start"), 1)

    def test_only_failed_auto_turn_at_next_limit_needs_review(self):
        other = self.command("add", home=str(self.homes[1]), label="B")["selected"]
        self.enable(other)
        self.enable()
        self.poll()
        self.recover()
        self.assertEqual(self.poll()["reason"], "resumed")
        self.a.status = "idle"
        self.a.turn["status"] = "failed"
        for used in (1, 95, 99):
            self.a.usage = used
            row = self.poll()
            self.assertIsNone(row["reviewID"])
            self.assertEqual(row["reason"], "resume-failed")
        self.a.usage = self.b.usage = 100
        cards = self.command()["profiles"]
        review = cards[0]["sessions"][0]["reviewID"]
        self.assertTrue(review)
        self.assertIsNone(cards[1]["sessions"][0]["reviewID"])
        self.store = engine.Store(self.store.root)
        self.assertEqual(self.poll()["reviewID"], review)
        with self.assertRaisesRegex(engine.StateError, "state-changed"):
            self.command("reviewed", other, thread="work", reviewID=review)
        with self.assertRaisesRegex(engine.StateError, "state-changed"):
            self.command("reviewed", thread="work", reviewID="stale")
        self.command("reviewed", thread="work", reviewID=review)
        row = self.poll()
        self.assertIsNone(row["reviewID"])
        self.assertTrue(row["watched"])
        self.assertEqual(self.a.effects.count("turn/start"), 1)

    def test_new_manual_turn_supersedes_a_failed_resume(self):
        self.enable()
        self.poll()
        self.recover()
        self.poll()
        self.a.status = "idle"
        self.a.turn["status"] = "failed"
        self.poll()
        self.a.turn = {"id": "manual", "status": "failed"}
        self.a.usage = 100
        self.assertIsNone(self.poll()["reviewID"])

    def test_completed_and_interrupted_turns_have_no_review(self):
        self.enable()
        self.poll()
        self.recover()
        self.poll()
        self.a.turn["status"] = "completed"
        self.a.status = "idle"
        self.a.usage = 100
        self.assertIsNone(self.poll()["reviewID"])
        self.a.turn = {"id": "manual", "status": "inProgress"}
        self.a.status = "active"
        self.assertIsNone(self.poll()["reviewID"])
        self.recover()
        self.assertEqual(self.poll()["reason"], "resumed")
        self.a.turn["status"] = "interrupted"
        self.a.status = "idle"
        self.a.usage = 100
        self.assertIsNone(self.poll()["reviewID"])

    def test_explicit_start_rejection_is_not_replayed(self):
        self.enable()
        self.poll()
        self.recover()
        original = self.a.call

        def reject(method, params=None):
            if method == "turn/start":
                raise RPCRejected("Request denied")
            return original(method, params)

        with patch.object(self.a, "call", side_effect=reject):
            self.assertEqual(self.poll()["reason"], "resume-failed")
        self.assertIsNone(self.poll()["reviewID"])
        self.a.usage = 101
        row = self.poll()
        self.assertTrue(row["reviewID"])
        self.assertFalse(row["pending"])
        self.command("reviewed", thread="work", reviewID=row["reviewID"])
        self.recover()
        self.assertIsNone(self.poll()["reviewID"])
        self.assertEqual(self.a.messages, [])

    def test_failed_load_and_successful_retry(self):
        self.enable()
        self.poll()
        self.recover()
        original = self.a.call

        def reject(method, params=None):
            if method == "thread/resume":
                raise RPCRejected("Cannot load history")
            return original(method, params)

        with patch.object(self.a, "call", side_effect=reject):
            self.assertEqual(self.poll()["reason"], "resume-failed")
        self.a.usage = 100
        self.assertTrue(self.poll()["reviewID"])
        self.recover()
        self.assertEqual(self.poll()["reason"], "resumed")
        self.a.usage = 100
        self.assertIsNone(self.poll()["reviewID"])
        self.assertEqual(len(self.a.messages), 1)

    def test_failed_start_response_is_reviewed_once_per_attempt(self):
        self.enable()
        self.poll()
        original = self.a.call
        def fail(method, params=None):
            response = original(method, params)
            if method == "turn/start":
                self.a.status = "idle"
                self.a.turn = dict(id=str(len(self.a.messages)), status="failed",
                                   error={"codexErrorInfo": "usageLimitExceeded"},
                                   completedAt=self.now)
                return {"turn": dict(self.a.turn)}
            return response

        reviews = set()
        with patch.object(self.a, "call", side_effect=fail):
            for _ in range(2):
                self.recover()
                self.assertEqual(self.poll()["reason"], "resume-failed")
                self.assertIsNone(self.poll()["reviewID"])
                self.a.usage = 100
                row = self.poll()
                self.assertTrue(row["reviewID"])
                reviews.add(row["reviewID"])
                self.command("reviewed", thread="work", reviewID=row["reviewID"])
                self.assertTrue(self.poll()["pending"])
                self.assertIsNone(self.poll()["reviewID"])
        self.assertEqual(len(reviews), 2)

    def test_thread_filters_and_no_persisted_prompt(self):
        self.a.name = None
        sessions = self.command("watch", thread="work")["profiles"][0]["sessions"]
        self.assertEqual([s["id"] for s in sessions], ["work"])
        self.assertNotIn("DO NOT SAVE", json.dumps(sessions))
        on_disk = self.store.path.read_text()
        self.assertNotIn("DO NOT SAVE", on_disk)
        self.assertNotIn("test@example.org", on_disk)
        self.assertEqual(self.store.path.stat().st_mode & 0o077, 0)

    def test_login_change_before_thread_resume_does_not_load_thread(self):
        self.enable()
        self.poll()
        self.recover()
        self.a.on_recheck = lambda: setattr(self.a, "user", "changed")
        self.assertEqual(self.poll()["reason"], "identity-mismatch")
        self.assertEqual(self.a.effects, ["turn/interrupt"])

    def test_invalid_queue_response_fails_closed(self):
        self.enable()
        self.a.queue = None
        self.assertEqual(self.poll()["reason"], "inspect-failed")
        self.assertEqual(self.a.effects, [])

    def test_pending_input_after_loading_thread_blocks_turn_start(self):
        self.enable()
        self.poll()
        self.recover()
        send = self.a.call

        def with_input(method, params=None):
            if method == "thread/resume":
                self.a.queue = [{"id": "user-added-message"}]
            return send(method, params)

        with patch.object(self.a, "call", side_effect=with_input):
            self.assertEqual(self.poll()["reason"], "state-changed")
        self.assertEqual(self.a.effects, ["turn/interrupt", "thread/resume"])

    def test_unrelated_interruption_does_not_create_an_automatic_resume(self):
        self.a.status = "idle"
        self.a.turn["status"] = "interrupted"
        self.enable()
        self.assertFalse(self.poll()["pending"])
        self.recover()
        self.poll()
        self.assertEqual(self.a.effects, [])

    def test_manual_reset_and_one_off_prompt_survive_restart(self):
        self.enable()
        self.assertTrue(self.poll()["pending"])
        text = "再開前に進捗を確認してください。\nOnly run tests."
        self.command("prompt", thread="work", text=text)
        self.assertEqual(self.a.effects, ["turn/interrupt"])
        self.now += 65
        self.a.usage = 0
        self.assertEqual(self.poll()["reason"], "confirming-reset")
        self.store = engine.Store(self.store.root)
        self.now += 15
        self.assertLess(self.now, self.a.reset)
        resumed = self.poll()
        self.assertEqual(resumed["reason"], "resumed")
        self.assertEqual(len(self.a.messages), 1)
        self.assertTrue(self.a.messages[0].endswith(text))
        self.assertIsNone(resumed["resumePrompt"])
        self.assertNotIn(text.splitlines()[0], self.store.path.read_text())
        self.poll()
        self.assertEqual(len(self.a.messages), 1)

    def test_custom_prompt_is_scoped_to_profile_and_repeats_only_if_selected(self):
        other = self.command("add", home=str(self.homes[1]), label="B")["selected"]
        self.enable()
        self.enable(other)
        self.command("prompt", other, thread="work", text="Only for B", repeat=True)
        self.poll()
        self.b.usage, self.b.reset = 1, self.b.reset + 604800
        self.recover()
        other_watch = self.command()["profiles"][1]["sessions"][0]
        self.assertEqual(self.a.messages, [engine.CONTINUE])
        self.assertEqual(len(self.b.messages), 1)
        self.assertTrue(self.b.messages[0].endswith("Only for B"))
        self.assertTrue(other_watch["repeatPrompt"])
        self.assertEqual(other_watch["resumePrompt"], "Only for B")
        self.command("prompt", other, thread="work", text="  ")
        self.assertNotIn("Only for B", self.store.path.read_text())

    def test_invalid_prompt_and_ambiguous_send(self):
        with self.assertRaises(engine.StateError):
            self.command("prompt", thread="work", text="Unwatched")
        self.enable()
        for text in [1, "x" * 4001, "a\x00b"]:
            with self.assertRaises(engine.StateError):
                self.command("prompt", thread="work", text=text)
        self.command("prompt", thread="work", text="Do not repeat")
        self.a.lose_ack = "turn/start"
        self.poll()
        self.recover()
        self.assertEqual(self.poll()["reason"], "verify")
        self.assertEqual(self.poll()["reason"], "verify")
        self.assertEqual(len(self.a.messages), 1)
        self.assertTrue(self.a.messages[0].endswith("Do not repeat"))

    def test_manual_takeover_drops_next_prompt(self):
        self.enable()
        self.command("prompt", thread="work", text="Next only")
        self.poll()
        self.a.turn = {"id": "manually-added", "status": "completed"}
        self.recover()
        self.assertIsNone(self.poll()["resumePrompt"])
        self.assertEqual(self.a.messages, [])

    def test_claude_cannot_become_a_codex_profile(self):
        del self.clients[str(self.homes[1])]
        data = self.command("add", provider="claude", home=str(self.homes[1]), label="Other")
        key = data["selected"]
        self.assertEqual(data["profiles"][1]["provider"], "claude")
        self.assertFalse(data["profiles"][1]["live"])
        self.assertFalse(data["profiles"][1]["enabled"])
        for op in ["watch", "stop", "launch", "rebind", "prompt"]:
            with self.assertRaises(engine.StateError):
                self.command(op, key, thread="work")
        with self.assertRaises(engine.StateError):
            self.command("settings", key, enabled=True)
        self.assertEqual(len(self.command("remove", key)["profiles"]), 1)
        self.assertTrue(self.homes[1].exists())
