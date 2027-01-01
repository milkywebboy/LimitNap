"""Offline policy checks. No account, network, Codex, or system clock needed."""

import json
import unittest

from limitnap.policy import at_limit, decide, windows


NOW = 1_800_000_000
RESET = NOW + 1200
WEEK = 10080


def window(used, reset=RESET, minutes=WEEK):
    return dict(usedPercent=used, resetsAt=reset, windowDurationMins=minutes)


def limits(used=95, reset=RESET, allowed=True, **fields):
    snapshot = dict(limitId="codex", primary=window(used, reset), secondary=None)
    snapshot.update(fields)
    return dict(accountId="a", ordinaryUsageAllowed=allowed,
                rateLimitsByLimitId={"codex": snapshot})


def thread(status="inProgress", code=None, **fields):
    turn = dict(id="t", status=status)
    if code is not None:
        turn.update(error=dict(codexErrorInfo=code), completedAt=NOW - 60)
    state = "active" if status == "inProgress" else "idle"
    result = dict(id="s", status=dict(type=state, activeFlags=[]),
                  turns=[turn], requests=[], goal=None)
    result.update(fields)
    return result


class PolicyTests(unittest.TestCase):
    def test_actual_quota_limit_for_reviews(self):
        for data in (limits(100), limits(101), limits(0, secondary=window(100)),
                     limits(0, rateLimitReachedType="rate_limit_reached")):
            self.assertTrue(at_limit(data, NOW))
        for data in (limits(95), limits(99.9), limits(100, NOW - 1),
                     limits(95, spendControlReached=True), limits(2, allowed=False),
                     limits(100, limitId="other"), limits("100"), {}):
            self.assertFalse(at_limit(data, NOW))

    def setUp(self):
        self.job = decide(limits(), thread(), now=NOW).job
        self.stopped = thread("interrupted")
        self.fresh = limits(0, RESET + WEEK * 60)

    def test_reserve_is_inclusive_even_when_usage_exceeds_100(self):
        for used in (95, 99.5, 100, 113):
            result = decide(limits(used), thread(), now=NOW)
            with self.subTest(used=used):
                self.assertEqual(result.action, "interrupt")
                self.assertEqual(result.job["kind"], "reserve")
                self.assertEqual(result.job["resetAt"], RESET)
        self.assertEqual(decide(limits(94.9), thread(), now=NOW).action, "idle")
        self.assertEqual(decide(limits(95), thread(), threshold=96, now=NOW).action, "idle")
        self.assertEqual(decide(limits(85), thread(), threshold=85, now=NOW).action, "interrupt")

    def test_recovery_after_restart_requires_observed_rollover(self):
        job = json.loads(json.dumps(self.job))
        for data, clock in ((self.fresh, RESET - 1), (limits(0), RESET + 5),
                            (limits(0, reset=None), RESET + 5), (limits(97), RESET + 5)):
            self.assertEqual(decide(data, self.stopped, job, now=clock).action, "wait")
        ready = decide(self.fresh, self.stopped, job, now=RESET + 5)
        self.assertEqual(ready.action, "resume")
        self.assertEqual(ready.job["turnId"], "t")

    def test_adopt_latest_quota_failure_then_resume_original_thread(self):
        for code in ("usageLimitExceeded", "rateLimitExceeded"):
            failed = thread("failed", code)
            failed["status"] = {"type": "notLoaded"}
            adoption = decide(limits(101, allowed=False), failed, now=NOW)
            self.assertEqual(adoption.action, "wait")
            self.assertEqual(adoption.job["kind"], "limit")
            self.assertEqual(adoption.job["threadId"], "s")
            self.assertEqual(adoption.job["turnId"], "t")
            self.assertEqual(adoption.job["resetAt"], RESET)
            self.assertEqual(decide(self.fresh, failed, adoption.job, now=RESET + 1).action,
                             "resume")

    def test_manual_reset_with_unchanged_or_new_deadline(self):
        for new_reset in (RESET, NOW + WEEK * 60):
            with self.subTest(new_reset=new_reset):
                data = limits(0, new_reset)
                first = decide(data, self.stopped, self.job, now=NOW + 20)
                self.assertEqual((first.action, first.reason), ("wait", "confirming-reset"))
                self.assertNotIn("earlyReset", self.job)
                saved = json.loads(json.dumps(first.job))
                fast = decide(data, self.stopped, saved, now=NOW + 29)
                self.assertEqual(fast.action, "wait")
                # Activity in another session may consume some restored allowance.
                for seconds in (30, 31, 32):
                    fresh = decide(limits(5, new_reset), self.stopped, fast.job, now=NOW + seconds)
                    self.assertEqual(fresh.action, "resume")
                    self.assertEqual(fresh.job["turnId"], "t")

    def test_manual_reset_after_quota_error_with_an_unused_window(self):
        failed = thread("failed", "usageLimitExceeded")
        failed["status"] = {"type": "systemError"}
        adoption = decide(limits(allowed=False, primary=window(101, RESET, 300)), failed, now=NOW)
        unused = limits(primary=window(0, None, 300))
        first = decide(unused, failed, adoption.job, now=NOW + 5)
        self.assertEqual(first.reason, "confirming-reset")
        self.assertEqual(decide(unused, failed, first.job, now=NOW + 20).action, "resume")
        self.assertEqual(decide(unused, failed, first.job, now=NOW + 20,
                                threshold=0).action, "review")

    def test_early_reset_restarts_observation_on_inconsistent_evidence(self):
        first = decide(limits(0), self.stopped, self.job, now=NOW + 10).job
        missing = window(0)
        del missing["resetsAt"]
        invalid = (limits(100), limits(94), limits(6), limits(0, allowed=False),
                   limits(0, allowed=None), limits(0, spendControlReached=True),
                   limits(0, rateLimitReachedType="rate_limit_reached"), limits(None),
                   limits(0, RESET - 100), limits(0, NOW), limits(0, 0), limits(1, None),
                   limits(primary=missing), limits(primary=window(0, RESET, 300)))
        for data in invalid:
            with self.subTest(data=data):
                check = decide(data, self.stopped, first, now=NOW + 25)
                self.assertEqual(check.action, "wait")
                self.assertNotIn("earlyReset", check.job)
                fresh = decide(limits(0), self.stopped, check.job, now=NOW + 40)
                self.assertEqual(fresh.reason, "confirming-reset")
        for later, at in ((self.fresh, NOW + 25), (limits(0), NOW + 1),
                          (limits(0), NOW + 131)):
            restart = decide(later, self.stopped, first, now=at)
            self.assertEqual(restart.reason, "confirming-reset")
            self.assertEqual(restart.job["earlyReset"]["at"], at)

    def test_manual_reset_requires_all_affected_windows_and_original_thread(self):
        initial = limits(96, secondary=window(100, RESET + 120, 300))
        job = decide(initial, thread(), now=NOW).job
        for secondary in (None, window(40, RESET + 120, 300), window(98, RESET + 120, 300)):
            partial = decide(limits(0, secondary=secondary), self.stopped, job, now=NOW + 20)
            self.assertEqual(partial.reason, "waiting-reset")
        data = limits(0, secondary=window(0, RESET + 120, 300))
        probe = decide(data, self.stopped, job, now=NOW + 40).job
        for change in (dict(requests=[{}]), dict(archived=True), dict(id="different")):
            decision = decide(data, dict(self.stopped, **change), probe, now=NOW + 60)
            self.assertEqual(decision.action, "review")
            self.assertNotIn("earlyReset", decision.job)
        new_turn = dict(self.stopped, turns=[dict(id="new", status="interrupted")])
        self.assertEqual(decide(data, new_turn, probe, now=NOW + 60).action, "clear")
        self.assertEqual(decide(data, self.stopped, probe, now=NOW + 60).action, "resume")

    def test_early_reset_requires_a_large_drop_and_supports_legacy_jobs(self):
        low = decide(limits(8), thread(), threshold=8, now=NOW).job
        self.assertEqual(decide(limits(3), self.stopped, low, threshold=8, now=NOW + 10).reason,
                         "waiting-reset")
        legacy = dict(self.job)
        legacy.pop("blockedUsage")
        self.assertEqual(decide(limits(1), self.stopped, legacy, now=NOW + 10).reason, "waiting-reset")
        first = decide(limits(0), self.stopped, legacy, now=NOW + 10)
        self.assertEqual(decide(limits(0), self.stopped, first.job, now=NOW + 25).action, "resume")
        self.assertEqual(decide(self.fresh, self.stopped, legacy, now=RESET + 1).action, "resume")

    def test_early_reset_tracks_an_additional_window_that_blocks_later(self):
        both = limits(100, secondary=window(100, RESET + 120, 300))
        job = decide(both, self.stopped, self.job, now=NOW + 1).job
        missing = decide(limits(0), self.stopped, job, now=NOW + 20)
        self.assertEqual(missing.reason, "waiting-reset")
        early = limits(0, secondary=window(0, RESET + 120, 300))
        probe = decide(early, self.stopped, job, now=NOW + 40)
        self.assertEqual(probe.reason, "confirming-reset")
        self.assertEqual(decide(early, self.stopped, probe.job, now=NOW + 55).action, "resume")

    def test_no_blind_replay_of_old_errors_or_message_matching(self):
        failed = thread("failed", "usageLimitExceeded")
        self.assertEqual(decide(self.fresh, failed, now=RESET + 10).action, "review")
        failed["turns"][0]["completedAt"] = NOW - 2 * WEEK * 60
        self.assertEqual(decide(limits(100), failed, now=NOW).action, "review")
        for status in ("completed", "interrupted", "failed"):
            other = thread(status, "unauthorized")
            other["turns"][0]["error"]["message"] = "usageLimitExceeded"
            self.assertEqual(decide(limits(100), other, now=NOW).action, "idle")
        self.assertEqual(decide(limits(100), self.stopped, now=NOW).action, "idle")

    def test_missing_failure_time_cannot_adopt_a_later_quota_window(self):
        failed = thread("failed", "usageLimitExceeded")
        failed["status"] = {"type": "notLoaded"}
        failed["turns"][0].pop("completedAt")
        later = NOW + WEEK * 60
        exhausted = limits(100, reset=later + 1200)
        decision = decide(exhausted, failed, now=later)
        self.assertEqual((decision.action, decision.reason), ("review", "unverified-limit"))
        self.assertIsNone(decision.job)
        failed["turns"][0]["completedAt"] = later - 60
        self.assertEqual(decide(exhausted, failed, now=later).action, "wait")

    def test_network_429_is_not_a_quota_failure(self):
        error = {"httpConnectionFailed": {"httpStatusCode": 429}}
        other = thread("failed", error)
        self.assertEqual(decide(limits(100), other, now=NOW).action, "idle")

    def test_daemon_system_error_requires_latest_structured_quota_failure(self):
        failed = thread("failed", "usageLimitExceeded")
        failed["status"] = {"type": "systemError"}
        adopted = decide(limits(100), failed, now=NOW)
        self.assertEqual(adopted.action, "wait")
        self.assertEqual(decide(self.fresh, failed, adopted.job, now=RESET + 1).action,
                         "resume")
        failed["turns"][0]["error"]["codexErrorInfo"] = "unauthorized"
        self.assertEqual(decide(limits(100), failed, now=NOW).action, "review")
        self.assertEqual(decide(self.fresh, failed, adopted.job, now=RESET + 1).action,
                         "review")

    def test_new_turn_supersedes_job(self):
        followup = thread("completed")
        followup["turns"][0]["id"] = "next"
        result = decide(self.fresh, followup, self.job, now=RESET + 1)
        self.assertEqual(result.action, "clear")
        self.assertIsNone(result.job)
        replaced = thread("completed")
        self.assertEqual(decide(self.fresh, replaced, self.job, now=RESET + 1).action, "review")

    def test_usage_is_bound_to_the_expected_account_and_thread(self):
        for wrong in ("different", None, ""):
            reading = dict(self.fresh, accountId=wrong)
            self.assertEqual(decide(reading, self.stopped, self.job, now=RESET + 1).action,
                             "review")
        elsewhere = dict(self.stopped, id="elsewhere")
        self.assertEqual(decide(self.fresh, elsewhere, self.job, now=RESET + 1).action, "review")
        self.assertEqual(decide(limits(), thread(accountId="b"), now=NOW).action, "review")

    def test_flags_goals_and_pending_requests_do_not_trigger_actions(self):
        for flag in ("waitingOnApproval", "waitingOnUserInput", "unknownFlag"):
            active = thread()
            active["status"]["activeFlags"].append(flag)
            self.assertEqual(decide(limits(), active, now=NOW).action, "idle")
        for changes in (dict(requests=[{}]), dict(goal={"status": "paused"}),
                        dict(goal={"status": "usageLimited"}), dict(goal={"status": "blocked"}),
                        dict(goal={"status": "complete"}), dict(archived=True)):
            self.assertNotEqual(decide(limits(), thread(**changes), now=NOW).action, "interrupt")
            self.assertEqual(decide(self.fresh, dict(self.stopped, **changes), self.job,
                                    now=RESET + 1).action, "review")

    def test_spend_controls_and_service_permission_outrank_percentages(self):
        for reading in (limits(0, RESET + 10, allowed=None),
                        limits(0, RESET + 10, allowed=False),
                        limits(0, RESET + 10, spendControlReached=True),
                        limits(0, RESET + 10, rateLimitReachedType="rate_limit_reached")):
            self.assertEqual(decide(reading, self.stopped, self.job, now=RESET + 1).action,
                             "wait")

    def test_both_windows_must_recover_and_wait_can_extend(self):
        later = RESET + 7200
        initial = limits(primary=window(95, RESET, 300), secondary=window(90, later))
        first = decide(initial, thread(), now=NOW)
        self.assertEqual(first.job["resetAt"], RESET)
        both = limits(primary=window(100, RESET, 300), secondary=window(99, later))
        extended = decide(both, self.stopped, first.job, now=RESET - 5)
        self.assertEqual(extended.job["resetAt"], later)
        self.assertEqual(first.job["resetAt"], RESET)
        short_only = limits(primary=window(3, RESET + 18000, 300))
        self.assertEqual(decide(short_only, self.stopped, extended.job, now=later + 1).action,
                         "wait")
        restored = limits(primary=window(3, RESET + 18000, 300),
                          secondary=window(0, later + WEEK * 60))
        self.assertEqual(decide(restored, self.stopped, extended.job, now=later + 1).action,
                         "resume")

    def test_unknown_deadline_is_not_permission(self):
        job = decide(limits(100, None), thread(), now=NOW).job
        self.assertIsNone(job["resetAt"])
        self.assertEqual(decide(self.fresh, self.stopped, job, now=RESET + 1).action, "wait")

    def test_bucket_selection_and_invalid_readings(self):
        legacy = {"rateLimits": {"primary": window(98)}}
        self.assertEqual(windows(legacy), [window(98)])
        self.assertEqual(windows(dict(legacy, rateLimitsByLimitId={"other": {}})), [])
        self.assertEqual(windows(limits(6, secondary=window(12))), [window(6), window(12)])
        for invalid in (True, None, -5, "90", float("nan"), float("inf")):
            self.assertEqual(windows(limits(invalid)), [])
            self.assertEqual(decide(limits(invalid), self.stopped, self.job, now=RESET + 1).action,
                             "wait")
            self.assertEqual(decide(limits(), thread(), threshold=invalid, now=NOW).action,
                             "review")


if __name__ == "__main__":
    unittest.main()
