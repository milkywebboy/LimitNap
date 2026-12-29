"""Exercise a real Codex daemon with two independent clients, entirely locally.

Run from the repo with python3 scripts/smoke_codex.py. Both clients share only
the temporary daemon. No sign-in, cloud model, real quota, or user thread.
"""
from contextlib import nullcontext
import json
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from limitnap import engine
from limitnap.rpc import Codex, find_codex

PROMPT_PROBE = "LimitNapLocalProbe"


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if not self.path.endswith("/responses"):
            self.send_error(404)
            return
        request = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.prompt_hits += request.count(PROMPT_PROBE.encode())
        if self.server.exhausted:
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {
                "type": "usage_limit_reached", "code": "usage_limit_reached",
                "message": "Limit reached", "resets_at": int(time.time()) + 1200,
                "resets_in_seconds": 1200, "plan_type": "plus",
            }}).encode())
            return
        self.server.seen.set()
        # Hold the first request in flight for the second client to interrupt.
        if not self.server.ready.wait(20):
            return
        item = dict(id="msg_1", type="message", role="assistant",
                    content=[dict(type="output_text", text="Local test complete.")])
        response = dict(id="resp_1", status="completed", output=[item])
        events = [
            dict(type="response.created", response={"id": "resp_1"}),
            dict(type="response.output_item.added", item=dict(item, content=[])),
            dict(type="response.output_item.done", item=item),
            dict(type="response.completed", response=response),
        ]
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
        except (BrokenPipeError, ConnectionResetError):
            pass  # Expected when the first turn was interrupted.


def check(value, message):
    if not value:
        raise RuntimeError(message)


def start(client, tid, prompt):
    result = client.call("turn/start", dict(threadId=tid, input=[
        dict(type="text", text=prompt, text_elements=[]),
    ]))
    return result["turn"]["id"]


def poll(client, tid, status):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        thread = engine.inspect(client, tid)
        if thread["turns"]:
            turn = thread["turns"][0]
            if turn["status"] == status:
                return turn
        time.sleep(0.08)
    raise RuntimeError(f"Timed out waiting for {status}.")


class FixtureAccount:
    """Supply account readings and adapt a local test provider to the allowlist.

    The production engine checks a signed-in OpenAI account. This isolated,
    unsigned provider can still exercise all real thread and turn operations.
    """
    def __init__(self, client, tid):
        self.client, self.tid, self.live = client, tid, client.live
        self.effects = []

    def call(self, method, params=None):
        if method == "account/read":
            return dict(account={"type": "chatgpt"}, userId="fixture-user")
        if method == "account/rateLimits/read":
            return self.limits
        if params and "threadId" in params:
            check(params["threadId"] == self.tid, "Unexpected thread.")
        if method in ("turn/interrupt", "thread/resume", "turn/start"):
            self.effects.append(method)
        reply = self.client.call(method, params)
        if method == "thread/list":
            for entry in reply["data"]:
                check(entry["id"] == self.tid and entry["modelProvider"] == "fixture",
                      "Unexpected thread or provider in temporary daemon.")
                entry["modelProvider"] = "openai"  # Read-side metadata only.
        return reply

    def set_usage(self, used, reset):
        self.limits = {
            "accountId": "fixture", "ordinaryUsageAllowed": used < 100,
            "rateLimits": {"primary": dict(usedPercent=used, windowDurationMins=10080,
                                            resetsAt=reset)},
        }

    def tick(self, watch, now, used, reset, expected):
        self.set_usage(used, reset)
        binding = {"identity": ["fixture-user", "fixture"], "threshold": 95}
        with patch("time.time", return_value=now):
            result = engine.tick(self, binding, self.limits, watch, lambda: None, True)
        check(result == expected, f"Expected {expected}, received {result}.")


def exercise_source(home, model, owner, watcher, tid):
    """The watch belongs to a different home, but the original server runs the turn."""
    source = engine.profile("original", home, "Original")
    source["identity"] = ["fixture-user", "other-workspace"]
    profile = engine.profile("owner", home / "other-home", "Owner")
    profile.update(identity=["fixture-user", "fixture"], enabled=True)
    profile["watches"][tid] = dict(id=tid, sourceProfile=source["id"])
    source_api = FixtureAccount(watcher, tid)
    owner_api = FixtureAccount(owner, tid)

    def connect(path):
        check(path == source["home"], "Cross-home operation targeted the wrong server.")
        return nullcontext(source_api)

    def owns_thread(candidate, identity, thread):
        # An unsigned fixture has no ChatGPT creator IDs in the local index.
        return candidate is source and list(identity) == profile["identity"] and thread == tid

    def scan(now, used, reset, workspace):
        source_api.set_usage(used, reset)
        source_api.limits["accountId"] = workspace
        owner_api.set_usage(used, reset)
        reasons = {}
        with patch("time.time", return_value=now), patch.object(engine, "owns_thread", owns_thread):
            engine.watch_source(owner_api, profile, source, profile["watches"], {"op": "poll"},
                                connect, {}, reasons, lambda: None)
        return reasons[tid]

    model.exhausted = False
    model.seen.clear()
    model.ready.clear()
    first = start(owner, tid, "Local cross-home watch test.")
    check(model.seen.wait(8), "Cross-home turn never reached the local model.")
    now = int(time.time())
    reset = now + 120
    check(scan(now, 95, reset, "other-workspace") == "source-account"
          and not source_api.effects, "Wrong workspace could interrupt the source.")
    check(scan(now, 95, reset, "fixture") == "waiting-reset", "Source did not pause.")
    check(poll(owner, tid, "interrupted")["id"] == first, "Wrong source turn interrupted.")
    model.ready.set()
    check(scan(reset + 1, 0, reset + 604800, "other-workspace") == "source-account"
          and source_api.effects == ["turn/interrupt"], "Wrong workspace could resume the source.")
    check(scan(reset + 2, 0, reset + 604800, "fixture") == "resumed", "Source did not resume.")
    check(poll(owner, tid, "completed")["id"] != first, "Missing source continuation.")
    scan(reset + 3, 1, reset + 604800, "fixture")
    check(not owner_api.effects and source_api.effects == ["turn/interrupt", "thread/resume", "turn/start"],
          "Cross-home control was duplicated or misrouted.")
    print("PASS: cross-home watch → wrong workspace blocked → owner at 95% interrupted "
          "→ wrong workspace still blocked → same source resumed once after reset.")


def exercise(home, executable, model):
    with Codex(str(home), executable) as owner, Codex(str(home), executable) as watcher:
        check(owner.live and watcher.live, "No shared server.")
        thread = owner.call("thread/start", dict(
            modelProvider="fixture", model="gpt-5.4", cwd=str(home),
            sandbox="read-only", approvalPolicy="never",
        ))["thread"]
        check(thread["modelProvider"] == "fixture", "Local fixture not selected.")
        tid = thread["id"]
        account = FixtureAccount(watcher, tid)
        first = start(owner, tid, "This turn is a local interruption test.")
        check(model.seen.wait(8), "The local model received no request.")
        watch = {"id": tid}
        now = int(time.time())
        reset = now + 120
        account.tick(watch, now, 95, reset, "waiting-reset")
        check(poll(owner, tid, "interrupted")["id"] == first, "Unexpected interruption.")
        account.tick(watch, reset + 1, 95, reset, "waiting-reset")
        model.ready.set()
        account.tick(watch, reset + 2, 0, reset + 604800, "resumed")
        check(poll(owner, tid, "completed")["id"] != first, "Missing second turn.")
        print("PASS: real Codex, two clients, local model, simulated 95% → interrupted "
              "→ wait → reset → same thread completed.")

        # A distinct interruption: server error before LimitNap saw the turn.
        model.exhausted = True
        third = start(owner, tid, "Local quota failure test.")
        failed = poll(owner, tid, "failed")
        check(failed["id"] == third and failed["error"]["codexErrorInfo"] == "usageLimitExceeded",
              "Local 429 did not produce a structured quota failure.")
        model.exhausted = False
        watch = {"id": tid}
        account.tick(watch, now, 100, reset, "limit-reached")
        account.tick(watch, reset + 2, 0, reset + 604800, "resumed")
        check(poll(owner, tid, "completed")["id"] != third, "Missing recovery turn.")
        print("PASS: local HTTP 429 → usageLimitExceeded → adopted at 100% "
              "→ simulated reset → same thread completed.")

        # Preserve the original deadline and simulate a manual quota reset.
        # The fixture counts occurrences in the actual model request body.
        model.exhausted = True
        fifth = start(owner, tid, "Local manual recovery test.")
        check(poll(owner, tid, "failed")["id"] == fifth, "Expected another quota stop.")
        model.exhausted = False
        watch = {"id": tid}
        engine.set_prompt(watch, PROMPT_PROBE, False)
        account.tick(watch, now, 100, reset, "limit-reached")
        account.tick(watch, now + 5, 0, reset, "confirming-reset")
        check(model.prompt_hits == 0, "Sent the prompt before confirmation.")
        account.tick(watch, now + 20, 0, reset, "resumed")
        check(poll(owner, tid, "completed")["id"] != fifth, "Manual reset did not recover.")
        check(model.prompt_hits == 1 and "resumePrompt" not in watch, "Unexpected prompt count.")
        print("PASS: local quota stop → two early readings → original thread "
              "→ custom one-time prompt received once by the local model.")

        # The server acknowledges turn/start before this local HTTP 429 arrives.
        model.exhausted = True
        seventh = start(owner, tid, "Local failed continuation test.")
        check(poll(owner, tid, "failed")["id"] == seventh, "Expected quota stop.")
        # Keep the new window aligned with the real server's completedAt.
        watch = {"id": tid}
        reset = int(time.time()) + 2
        account.tick(watch, reset - 1, 100, reset, "limit-reached")
        check("reviewID" not in watch, "Manual failure triggered a review.")
        account.tick(watch, reset + 2, 0, reset + 604800, "resumed")
        check(poll(owner, tid, "failed")["id"] != seventh, "Expected a failed continuation.")
        account.tick(watch, reset + 3, 95, reset + 604800, "resume-failed")
        check("reviewID" not in watch, "Review at the reserve threshold.")
        account.tick(watch, reset + 4, 100, reset + 604800, "limit-reached")
        check(watch.get("reviewID"), "Missing review at the next limit.")
        print("PASS: acknowledged auto-resume → local HTTP 429 → no review at 95% "
              "→ flagged at the next 100%.")
        exercise_source(home, model, owner, watcher, tid)


def main():
    executable = find_codex()
    with tempfile.TemporaryDirectory(prefix="ln-", dir="/tmp") as temp, \
            ThreadingHTTPServer(("127.0.0.1", 0), LocalModel) as model:
        home = Path(temp).resolve()
        model.exhausted = False
        model.prompt_hits = 0
        model.seen = threading.Event()
        model.ready = threading.Event()
        threading.Thread(target=model.serve_forever, daemon=True).start()
        (home / "config.toml").write_text(f'''model_provider = "fixture"
model = "gpt-5.4"
cli_auth_credentials_store = "ephemeral"
check_for_update_on_startup = false
[analytics]
enabled = false
[model_providers.fixture]
name = "Local test"
base_url = "http://127.0.0.1:{model.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
''')
        os.environ.clear()
        os.environ.update(HOME=str(home), CODEX_HOME=str(home), TMPDIR=temp,
                          PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                          HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                          NO_PROXY="127.0.0.1,localhost")
        os.chdir(home)
        daemon = subprocess.Popen([executable, "app-server", "--listen", "unix://"],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            socket = home / "app-server-control/app-server-control.sock"
            deadline = time.monotonic() + 10
            while not socket.is_socket():
                check(daemon.poll() is None and time.monotonic() < deadline,
                      "Codex did not create its temporary control socket.")
                time.sleep(0.05)
            exercise(home, executable, model)
        finally:
            model.ready.set()
            model.shutdown()
            daemon.terminate()
            try:
                daemon.wait(timeout=3)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait()
            os.chdir("/")


if __name__ == "__main__":
    main()
