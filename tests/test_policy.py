"""Offline policy checks. No account, network, Codex, or system clock needed."""

import json
import unittest

from limitnap.policy import decide, windows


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
