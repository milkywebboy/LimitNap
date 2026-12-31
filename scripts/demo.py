"""Run the real pause and resume policy on a simulated Codex conversation."""

from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from limitnap.policy import decide


def main():
    reset = 1_800_000_000  # 08:00 UTC
    turn = dict(id="t1", status="inProgress")
    chat = dict(id="api-tests", status=dict(type="active"), turns=[turn])
    messages = {
        ("idle", "below-threshold"): "Keep working on the API tests.",
        ("interrupt", "reserve-threshold"): "Pause at the 95% threshold.",
        ("wait", "waiting-reset"): "Wait for the usage reading to confirm the reset.",
        ("resume", "quota-restored"): "Resume the API tests in the same chat.",
    }

    print("LimitNap offline demo | Codex 5-hour usage | Expected reset at 08:00 UTC")
    job = None
    for offset, used, deadline in [(-30, 94, reset), (-15, 95, reset),
                                   (0, 95, reset), (15, 0, reset + 5 * 3600)]:
        now = reset + offset
        window = dict(usedPercent=used, resetsAt=deadline, windowDurationMins=300)
        limits = dict(accountId="demo", ordinaryUsageAllowed=True, rateLimits=dict(primary=window))
        result = decide(limits, chat, job, now=now)
        clock = datetime.fromtimestamp(now, timezone.utc).strftime("%H:%M:%S")
        print(f"{clock}  {used:2}%  {messages[result.action, result.reason]}")
        job = result.job
        if result.action == "interrupt":
            # Simulate Codex confirming the interruption on the next poll.
            turn["status"] = "interrupted"
            chat["status"]["type"] = "idle"


if __name__ == "__main__":
    main()
