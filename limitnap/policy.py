"""Quota decisions for one explicitly watched thread. No I/O or model calls.

The caller binds the thread to its account, journals actions before dispatch,
and confirms that an interrupt succeeded before treating it as a reserve stop.
All dates here and in the persisted job are Unix seconds.
"""

from dataclasses import dataclass
import math
import time
from typing import Optional


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    job: Optional[dict] = None


_CODES = ("usageLimitExceeded", "rateLimitExceeded")
_SLOTS = ("primary", "secondary")
_MIN_CONFIRM_SECONDS = 10
_MAX_CONFIRM_SECONDS = 120


def _number(x):
    return type(x) is int or (type(x) is float and math.isfinite(x))


def _snapshot(limits):
    buckets = limits.get("rateLimitsByLimitId")
    if buckets:
        bucket = buckets.get("codex") if isinstance(buckets, dict) else None
    else:
        bucket = limits.get("rateLimits")
    if isinstance(bucket, dict) and bucket.get("limitId") in (None, "codex"):
        return bucket
    return {}


def _readings(bucket):
    for slot in _SLOTS:
        window = bucket.get(slot)
        if not isinstance(window, dict):
            continue
        used = window.get("usedPercent")
        if _number(used) and used >= 0:
            yield slot, window


def windows(limits):
    """Valid Codex usage windows in API order. Primary can be weekly."""
    return [window for _, window in _readings(_snapshot(limits))]


def _reset(window):
    value = window.get("resetsAt")
    return value if _number(value) and value > 0 else None


def at_limit(limits, now=None):
    """Subscription exhaustion is independent of the user's reserve threshold."""
    now = time.time() if now is None else now
    bucket = _snapshot(limits)
    return (bucket.get("rateLimitReachedType") == "rate_limit_reached"
            or any(w["usedPercent"] >= 100 and (w.get("resetsAt") is None
                                                or (_reset(w) or 0) > now)
                   for _, w in _readings(bucket)))


def _duration(window):
    value = window.get("windowDurationMins")
    return value if _number(value) and value > 0 else None


def _clear_probe(job):
    if not job or "earlyReset" not in job:
        return job
    clean = dict(job)
    del clean["earlyReset"]
    return clean


def _record(job, blocking):
    # Other sessions can consume the second window while we wait for the first.
    # Never shorten an existing deadline on a delayed or out-of-order reading.
    deadlines = dict(job.get("deadlines", {}))
    blocked = dict(job.get("blockedUsage", {}))
    durations = dict(job.get("durations", {}))
    for key, window in blocking.items():
        deadlines[key] = max(_reset(window) or 0, deadlines.get(key) or 0) or None
        blocked[key] = window["usedPercent"]
        durations.setdefault(key, _duration(window))
    eta = max(deadlines.values()) if deadlines and all(deadlines.values()) else None
    return dict(_clear_probe(job), deadlines=deadlines, resetAt=eta,
                blockedUsage=blocked, durations=durations)


def _recovery(job, current, now):
    # An ordinary rollover has a new, future deadline after the old one expired.
    # An early reset has no reliable event ID. Require a large usage drop and
    # two consistent readings from separate scans before accepting it.
    wait = Decision("wait", "waiting-reset", _clear_probe(job))
    if not job.get("deadlines") or not job.get("durations"):
        return wait
    for key, duration in job["durations"].items():
        if key not in current or _duration(current[key]) != duration:
            return wait
    early = {}
    for key, deadline in job["deadlines"].items():
        if not deadline or key not in current:
            return wait
        window = current[key]
        reset = _reset(window)
        if deadline <= now and reset and reset > now:
            continue
        used = window["usedPercent"]
        # Older jobs lack a baseline. Only a completely empty window qualifies.
        prior = job.get("blockedUsage", {}).get(key, 0)
        if not job["durations"].get(key) or used > 5 or used > prior / 4:
            return wait
        # A fresh unused window may have an explicit null until first use.
        # Missing fields, expired deadlines and time moving backwards are unsafe.
        unused = used == 0 and "resetsAt" in window and window["resetsAt"] is None
        if not unused and (not reset or reset <= now or reset < deadline):
            return wait
        early[key] = reset

    if early:
        probe = job.get("earlyReset", {})
        seen = probe.get("at")
        if (probe.get("windows") != early or not _number(seen)
                or not 0 <= now - seen <= _MAX_CONFIRM_SECONDS):
            probe = {"at": now, "windows": early}
        if now - probe["at"] < _MIN_CONFIRM_SECONDS:
            return Decision("wait", "confirming-reset", dict(job, earlyReset=probe))
    return Decision("resume", "quota-restored", job)


def _quota_failure(turn):
    error = turn.get("error")
    return (turn.get("status") == "failed" and isinstance(error, dict)
            and error.get("codexErrorInfo") in _CODES)


def _current_failure(turn, blocking, now):
    # Older servers may omit completedAt. A live exhausted window is still
    # required. Reject a timestamp that demonstrably predates every window.
    completed = turn.get("completedAt")
    if completed is None:
        return True
    if not _number(completed) or not 0 < completed <= now + 60:
        return False
    for window in blocking.values():
        duration, reset = _duration(window), _reset(window)
        if duration and completed < max(now, reset or now) - duration * 60 - 60:
            continue
        return True
    return False


def decide(limits, thread, job=None, threshold=95, now=None):
    """Choose a single action from a fresh quota reading and latest turn."""
    now = time.time() if now is None else now
    if not _number(threshold) or not 0 < threshold <= 100:
        return Decision("review", "invalid-policy", _clear_probe(job))

    account = limits.get("accountId")
    tid = thread.get("id")
    if (not isinstance(account, str) or not account or not tid
            or (thread.get("accountId") and thread["accountId"] != account)
            or (job is not None and (job.get("accountId") != account
                                     or job.get("threadId") != tid))):
        return Decision("review", "identity-mismatch", _clear_probe(job))

    turns = thread.get("turns") or []
    if not turns or not isinstance(turns[-1], dict) or not turns[-1].get("id"):
        return Decision("review", "thread-changed", _clear_probe(job)) if job else Decision("idle", "inactive")
    turn = turns[-1]
    if job and turn["id"] != job.get("turnId"):
        return Decision("clear", "new-turn")

    status = thread.get("status") or {}
    state = status.get("type") if isinstance(status, dict) else None
    # A real daemon can leave a thread in systemError after HTTP 429. Only the
    # latest structured quota failure authorizes treating that state as stopped.
    stopped = state in ("idle", "notLoaded") or (state == "systemError" and _quota_failure(turn))
    if (not stopped and state != "active") or thread.get("archived"):
        return Decision("review", "thread-changed", _clear_probe(job))
    if status.get("activeFlags") or thread.get("requests"):
        return Decision("review" if job else "idle", "pending-input", _clear_probe(job))
    goal = thread.get("goal")
    if goal is not None and (not isinstance(goal, dict) or goal.get("status") != "active"):
        return Decision("review" if job or _quota_failure(turn) else "idle", "goal-paused", _clear_probe(job))

    bucket = _snapshot(limits)
    current = dict(_readings(bucket))
    blocking = {k: w for k, w in current.items() if w["usedPercent"] >= threshold}
    if not current or any(bucket.get(k) is not None and k not in current for k in _SLOTS):
        return Decision("wait" if job else "review", "usage-unavailable", _clear_probe(job))

    if job is None:
        if state == "active" and turn.get("status") == "inProgress":
            if not blocking:
                return Decision("idle", "below-threshold")
            kind = "reserve"
        elif stopped and _quota_failure(turn):
            exhausted = {k: w for k, w in blocking.items() if w["usedPercent"] >= 100}
            if not exhausted or not _current_failure(turn, exhausted, now):
                return Decision("review", "unverified-limit")
            kind = "limit"
        else:
            return Decision("idle", "inactive")

        pending = _record({
            "kind": kind,
            "accountId": account,
            "threadId": tid,
            "turnId": turn["id"],
            "durations": {k: _duration(w) for k, w in current.items()},
            "goalCreatedAt": goal.get("createdAt") if goal else None,
            "hasGoal": goal is not None,
        }, blocking)
        if kind == "reserve":
            return Decision("interrupt", "reserve-threshold", pending)
        return Decision("wait", "limit-reached", pending)

    unchanged = ((job.get("kind") == "reserve" and turn.get("status") == "interrupted")
                 or (job.get("kind") == "limit" and _quota_failure(turn)))
    if (not unchanged or not stopped
            or job.get("hasGoal") != (goal is not None)
            or (goal and goal.get("createdAt") != job.get("goalCreatedAt"))):
        return Decision("review", "thread-changed", _clear_probe(job))
    if blocking:
        return Decision("wait", "waiting-reset", _record(job, blocking))
    if (limits.get("ordinaryUsageAllowed") is not True
            or bucket.get("spendControlReached") is True or bucket.get("rateLimitReachedType")):
        return Decision("wait", "usage-blocked", _clear_probe(job))
    return _recovery(job, current, now)
