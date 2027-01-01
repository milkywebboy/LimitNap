"""LimitNap local control plane. All persisted state is per Codex home."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

from .history import other_history, owns_thread
from .policy import at_limit, decide, windows
from .rpc import Codex, RPCError, RPCRejected, find_codex

ROOT = Path.home() / "Library/Application Support/LimitNap"
CONTINUE = ("The subscription window has reset. Continue the interrupted task in this "
            "conversation. Check the current state first, avoid repeating completed "
            "steps or side effects, and keep all previous permissions and constraints. "
            "If the task is already complete or needs my input, stop and tell me.")


class StateError(Exception):
    pass


def profile(key, home, label, provider="codex"):
    return dict(id=key, home=str(Path(home).expanduser().resolve()), label=label,
                provider=provider, threshold=95, enabled=False, watches={})


def default_state():
    return {"version": 1, "profiles": [
        profile("default", Path.home() / ".codex", "Codex")
    ]}


class Store:
    def __init__(self, root=ROOT):
        self.root = root
        self.path = root / "state.json"

    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / "monitor.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise StateError("busy")
            data = json.loads(self.path.read_text()) if self.path.exists() else default_state()
            if data.get("version") != 1:
                raise StateError("state-version")
            yield data

    def save(self, state):
        with tempfile.NamedTemporaryFile("w", dir=self.root, delete=False) as f:
            json.dump(state, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, self.path)
        fd = os.open(self.root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def identity(api):
    def read_account():
        data = api.call("account/read", {"refreshToken": False})
        account = data.get("account") or {}
        if account.get("type") != "chatgpt" or not data.get("userId"):
            raise StateError("sign-in")
        return data, account

    before, account = read_account()
    limits = api.call("account/rateLimits/read")
    if not limits.get("accountId"):
        raise StateError("no-account")
    after, current_account = read_account()
    # These RPCs are separate reads. Do not bind a user from one login to the
    # quota account of another when the desktop login changes between them.
    if before["userId"] != after["userId"] or account != current_account:
        raise StateError("identity-mismatch")
    for data in (before, after):
        routing = data.get("workspaceRouting")
        if routing is not None:
            if (not isinstance(routing, dict)
                    or routing.get("chatgptAccountId") != limits["accountId"]):
                raise StateError("identity-mismatch")
    return (after["userId"], limits["accountId"]), current_account, limits


def thread_list(api, ids=None):
    params = dict(currentAccountOnly=True, useStateDbOnly=True, limit=60,
                  sortKey="updated_at", sourceKinds=["cli", "appServer", "vscode", "exec"])
    if ids is not None:
        if not ids:
            return {}
        params["includedThreadIds"] = list(ids)
    rows = api.call("thread/list", params)["data"]
    return {t["id"]: t for t in rows if not t.get("parentThreadId") and not t.get("ephemeral")
            and not t.get("attachedToThreadId") and not t.get("archived")
            and (ids is None or t["id"] in ids) and t.get("modelProvider") == "openai"}


def inspect(api, tid):
    req = {"threadId": tid}
    thread = api.call("thread/read", req)["thread"]
    if thread["id"] != tid or thread.get("parentThreadId"):
        raise StateError("thread-changed")
    latest = api.call("thread/turns/list", dict(req, itemsView="notLoaded",
                                                 limit=1, sortDirection="desc"))["data"]
    queue = api.call("thread/queue/list", dict(req, limit=1))["data"]
    goal = api.call("thread/goal/get", req)["goal"]
    if not isinstance(queue, list) or not isinstance(latest, list):
        raise StateError("inspect-failed")
    return dict(thread, turns=latest, requests=queue, goal=goal)


def title(t):
    # Never use a prompt preview as a title.
    return " ".join((t.get("name") or "").split())[:100] or "Session " + t["id"][-8:]


def set_prompt(watch, text, repeat):
    if (not isinstance(text, str) or len(text) > 4000 or "\0" in text
            or type(repeat) is not bool):
        raise StateError("invalid-prompt")
    if watch.get("uncertain"):
        raise StateError("state-changed")
    if text.strip():
        watch.update(resumePrompt=text, repeatPrompt=repeat)
    else:
        watch.pop("resumePrompt", None)
        watch.pop("repeatPrompt", None)


def continuation(watch):
    prompt = watch.get("resumePrompt")
    if not prompt:
        return CONTINUE
    return CONTINUE + "\n\nAdditional instructions for this continuation:\n" + prompt


def forget_confirmation(watch):
    if watch.get("job"):
        watch["job"].pop("earlyReset", None)


def clear_review(watch):
    watch.pop("resumeAttempt", None)
    watch.pop("reviewID", None)


def observe_resume(watch, last, limits):
    """Only a confirmed failure of our own latest continuation is reviewable."""
    attempt = watch.get("resumeAttempt")
    if not attempt or not last.get("id"):
        return
    if last["id"] != attempt["turnId"]:
        # A stale snapshot can still show the turn we resumed from.
        if last["id"] != watch.get("lastResumed"):
            clear_review(watch)
        return
    if not attempt["failed"]:
        if last.get("status") in ("completed", "interrupted"):
            clear_review(watch)
            return
        if last.get("status") != "failed":
            return
        attempt["failed"] = True
        watch["last"] = "resume-failed"
    if not watch.get("reviewID") and at_limit(limits):
        watch["reviewID"] = uuid.uuid4().hex


def apply_action(api, binding, watch, decision, save, validate=None):
    """Revalidate after disk/network delays. Journal before any ambiguous send."""
    tid = watch["id"]
    action, job = decision.action, decision.job
    turn = job["turnId"]
    if tid not in thread_list(api, [tid]):
        return "thread-changed"
    if action == "resume":
        owner, _, initial = identity(api)
        if list(owner) != binding["identity"]:
            return "identity-mismatch"
        before = decide(initial, inspect(api, tid), watch.get("job"), binding["threshold"])
        if before.action != "resume":
            return "state-changed"
        if validate:
            validate(tid)
        try:
            loaded = api.call("thread/resume", {"threadId": tid, "excludeTurns": True})
            if (loaded.get("thread") or {}).get("id") != tid:
                return "thread-changed"
        except RPCRejected:
            # Loading history did not send a message. Keep the pending job.
            watch.pop("reviewID", None)
            watch["resumeAttempt"] = dict(turnId=turn, failed=True)
            save()
            return "resume-failed"
    fresh, _, limits = identity(api)
    if list(fresh) != binding["identity"]:
        return "identity-mismatch"
    check = decide(limits, inspect(api, tid), watch.get("job"), binding["threshold"])
    if check.action != action or not check.job or check.job["turnId"] != turn:
        return "state-changed"
    if validate:
        validate(tid)

    # A crash after dispatch must never send another continuation on restart.
    if action == "resume":
        clear_review(watch)
    watch["uncertain"] = action
    save()
    if action == "interrupt":
        api.call("turn/interrupt", {"threadId": tid, "turnId": turn})
        for _ in range(16):
            t = inspect(api, tid)
            last = (t["turns"] or [{}])[0]
            if last.get("id") != turn:
                break
            if last.get("status") == "interrupted" and t["status"]["type"] != "active":
                watch.update(job=check.job, last="paused", at=int(time.time()))
                del watch["uncertain"]
                save()
                return "waiting-reset"
            time.sleep(.2)
    else:
        try:
            r = api.call("turn/start", {
                "threadId": tid,
                "input": [{"type": "text", "text": continuation(watch), "text_elements": []}],
            })
        except RPCRejected:
            # No new turn to follow. Tie the rejection to the stopped turn
            # and never automatically replay this submission.
            watch.update(last="resume-failed", at=int(time.time()), lastResumed=turn,
                         resumeAttempt=dict(turnId=turn, failed=True))
            watch.pop("job", None)
            del watch["uncertain"]
            save()
            return "resume-failed"
        new = r.get("turn") or {}
        if (isinstance(new, dict) and new.get("id") and new["id"] != turn
                and new.get("status") in ("inProgress", "completed", "failed")):
            failed = new["status"] == "failed"
            if new["status"] != "completed":
                watch["resumeAttempt"] = dict(turnId=new["id"], failed=failed)
            watch.update(last="resume-failed" if failed else "resumed", at=int(time.time()),
                         lastResumed=turn)
            watch.pop("job", None)
            del watch["uncertain"]
            if not watch.get("repeatPrompt"):
                set_prompt(watch, "", False)
            save()
            return watch["last"]
    return "verify"


def tick(api, binding, limits, watch, save, mutate, validate=None):
    if watch.get("uncertain"):
        return "verify"
    thread = inspect(api, watch["id"])
    last = (thread["turns"] or [{}])[0]
    observe_resume(watch, last, limits)
    if last.get("id") and last["id"] == watch.get("lastResumed"):
        return "resume-failed" if watch.get("last") == "resume-failed" else "verify"
    d = decide(limits, thread, watch.get("job"), binding["threshold"])
    if d.action == "clear":
        watch.pop("job", None)
        # A manual continuation supersedes the pending turn and its one-off instruction.
        if not watch.get("repeatPrompt"):
            set_prompt(watch, "", False)
    if d.action == "review":
        forget_confirmation(watch)
    if d.action == "wait" and d.job:
        watch["job"] = d.job
    if d.action in ("interrupt", "resume"):
        if not mutate:
            return "ready-" + d.action
        if not api.live:
            return "read-only"
        if d.action == "resume" and watch.get("at", 0) + 60 > time.time():
            return "cooldown"
        result = apply_action(api, binding, watch, d, save, validate)
        if result != "resumed":
            forget_confirmation(watch)
        return result
    if last.get("status") == "inProgress" and thread["status"]["type"] == "notLoaded":
        return "private-turn"
    if (watch.get("resumeAttempt", {}).get("failed")
            and d.reason in ("inactive", "unverified-limit", "thread-changed")):
        return "resume-failed"
    return d.reason


def start_desktop(p, root):
    """Launch an independent window, without quitting or altering the existing app."""
    app = Path("/Applications/ChatGPT.app")
    if not app.is_dir():
        raise StateError("missing-app")
    env = dict(os.environ, CODEX_HOME=p["home"])
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "CODEX_THREAD_ID",
                 "CODEX_APP_SERVER_FORCE_CLI", "CODEX_CLI_PATH", "CODEX_APP_SERVER_WS_URL"):
        env.pop(name, None)
    user_data = str(root / "windows" / p["id"])
    folder = root / "sockets"
    folder.mkdir(mode=0o700, exist_ok=True)
    sock = str(folder / (p["id"] + ".sock"))
    wrapper = Path(__file__).resolve().parents[1] / "desktop-bridge"
    if not os.access(wrapper, os.X_OK):
        raise StateError("missing-bridge")
    # Only this separate desktop instance uses the transport adapter. There is
    # no global shell configuration, login file swap, or network listener.
    subprocess.run(["/usr/bin/open", "-n", "--env", "CODEX_HOME=" + p["home"],
                    "--env", "CODEX_CLI_PATH=" + str(wrapper),
                    "--env", "LIMITNAP_CODEX=" + find_codex(),
                    "--env", "LIMITNAP_SOCKET=" + sock,
                    "--env", "CODEX_ELECTRON_USER_DATA_PATH=" + user_data,
                    str(app), "--args", "--user-data-dir=" + user_data],
                   env=env, capture_output=True, check=True, timeout=15)
    p["socket"] = sock
    for _ in range(30):
        if Path(sock).is_socket():
            break
        time.sleep(.2)


def card(p):
    return dict(id=p["id"], label=p["label"], enabled=p["enabled"],
                provider=p.get("provider", "codex"),
                threshold=p["threshold"], live=False, windows=[], sessions=[], error=None)


def monitored(p, rows, reasons, sources):
    out = []
    for tid, w in p["watches"].items():
        job = w.get("job") or {}
        t = rows.get(tid, {})
        out.append(dict(id=tid, name=title(t) if t else w["name"], watched=True,
                        status=(t.get("status") or {}).get("type", "unknown"),
                        reason=reasons.get(tid, "offline"), eta=job.get("resetAt"),
                        resumePrompt=w.get("resumePrompt"), repeatPrompt=w.get("repeatPrompt", False),
                        pending=bool(job), last=w.get("last"), at=w.get("at"),
                        reviewID=w.get("reviewID"), sourceProfile=w.get("sourceProfile"),
                        sourceLabel=sources.get(w.get("sourceProfile"), {}).get("label")))
    return out


def connect(client, profile):
    options = {"socket_path": profile["socket"]} if profile.get("socket") else {}
    return client(profile["home"], **options)


def stop_watch(api, p, tid, save, validate=None):
    if not api.live or tid not in p["watches"] or tid not in thread_list(api, [tid]):
        raise StateError("read-only")
    current, _, _ = identity(api)
    thread = inspect(api, tid)
    last = (thread["turns"] or [{}])[0]
    if (list(current) != p["identity"] or thread["status"]["type"] != "active"
            or last.get("status") != "inProgress" or thread["requests"]
            or thread["status"].get("activeFlags")):
        raise StateError("state-changed")
    if validate:
        validate(tid)
    # A manual stop disarms this session before making the request.
    p["watches"].pop(tid)
    save()
    api.call("turn/interrupt", {"threadId": tid, "turnId": last["id"]})


def watch_source(owner_api, p, source, watches, command, client, rows, reasons, save):
    """Use the original shared server with the watch owner's policy and identity."""
    def hold(tid, reason):
        forget_confirmation(watches[tid])
        reasons[tid] = reason

    remaining = set(watches)
    for tid in watches:
        if not source or not owns_thread(source, p["identity"], tid):
            hold(tid, "source-missing")
        elif tid in source["watches"]:
            hold(tid, "source-conflict")
        else:
            continue
        remaining.remove(tid)
    if not remaining:
        return
    try:
        with connect(client, source) as api:
            if not api.live:
                raise StateError("source-offline")
            who, _, limits = identity(api)
            if list(who) != p["identity"]:
                raise StateError("source-account")
            visible = thread_list(api, remaining)

            def validate(tid):
                # The two windows can change logins independently while polling.
                if tid not in thread_list(api, [tid]) or not owns_thread(source, who, tid):
                    raise StateError("source-missing")
                if identity(owner_api)[0] != who or identity(api)[0] != who:
                    raise StateError("source-account")

            for tid in sorted(remaining):
                try:
                    if tid not in visible:
                        raise StateError("source-missing")
                    rows[tid] = visible[tid]
                    if command.get("op") == "stop" and command.get("thread") == tid:
                        stop_watch(api, p, tid, save, validate)
                        rows.pop(tid, None)
                    else:
                        mutate = p["enabled"] and command.get("op") == "poll"
                        reasons[tid] = tick(api, p, limits, watches[tid], save, mutate, validate)
                except (RPCError, StateError, KeyError, ValueError) as exc:
                    if command.get("op") == "stop" and command.get("thread") == tid:
                        raise
                    if str(exc) in ("source-account", "sign-in", "identity-mismatch"):
                        raise StateError("source-account") from exc
                    reason = "source-missing" if str(exc) == "source-missing" else "inspect-failed"
                    hold(tid, "verify" if watches[tid].get("uncertain") else reason)
                remaining.remove(tid)
    except (RPCError, StateError, KeyError, ValueError, OSError) as exc:
        if command.get("op") == "stop" and command.get("thread") in remaining:
            raise StateError("state-changed") from exc
        reason = str(exc) if isinstance(exc, StateError) and str(exc).startswith("source-") else "source-offline"
        for tid in remaining:
            hold(tid, "verify" if watches[tid].get("uncertain") else reason)


def scan(p, command, save, client=Codex, root=ROOT, sources=None):
    sources = sources or {}
    result, reasons, rows = card(p), {}, {}
    if result["provider"] == "claude":
        from . import claude
        result.update(claude.read_usage(p["home"], root))
        result["enabled"] = False
        return result
    if result["provider"] != "codex":
        return dict(result, enabled=False, error="invalid-profile")
    op = command.get("op", "status")
    try:
        with connect(client, p) as api:
            result["live"] = api.live
            who, account, limits = identity(api)
            if "identity" not in p:
                p["identity"] = list(who)
                save()
            if p["identity"] != list(who):
                raise StateError("identity-mismatch")
            result.update(live=api.live, email=account.get("email"), windows=windows(limits),
                          workspace=account.get("workspaceName"), checked=int(time.time()))
            rows = thread_list(api)
            local = {tid for tid, w in p["watches"].items() if "sourceProfile" not in w}
            missing = local - set(rows)
            if missing:
                rows.update(thread_list(api, missing))
            if op == "watch-history":
                tid = command["thread"]
                source = sources.get(command.get("sourceProfile"))
                if (not source or tid in p["watches"] or len(p["watches"]) >= 30
                        or tid in rows or not owns_thread(source, who, tid)
                        or tid in thread_list(api, [tid])):
                    raise StateError("not-listed")
                if tid in source["watches"] or any(
                        a["watches"].get(tid, {}).get("sourceProfile") == source["id"]
                        for a in sources.values()):
                    raise StateError("source-conflict")
                entry = next((r for r in other_history(sources.values(), who, rows)
                              if r["id"] == tid and r["sourceProfile"] == source["id"]), None)
                if not entry or identity(api)[0] != who:
                    raise StateError("state-changed")
                p["watches"][tid] = dict(id=tid, name=entry["name"], sourceProfile=source["id"])
                save()
            if op == "watch":
                tid = command["thread"]
                if (tid not in rows or len(p["watches"]) >= 30
                        or any(a["watches"].get(tid, {}).get("sourceProfile") == p["id"]
                               for a in sources.values())):
                    raise StateError("not-listed")
                p["watches"].setdefault(tid, dict(id=tid, name=title(rows[tid])))
                save()
            if op == "stop" and "sourceProfile" not in p["watches"].get(command["thread"], {}):
                stop_watch(api, p, command["thread"], save)
            groups = {}
            for tid, w in p["watches"].items():
                if "sourceProfile" in w:
                    # Even an identical UUID at the local home is not our target.
                    rows.pop(tid, None)
                    groups.setdefault(w["sourceProfile"], {})[tid] = w
                    continue
                if tid not in rows:
                    forget_confirmation(w)
                    reasons[tid] = "not-listed"
                    continue
                try:
                    reasons[tid] = tick(api, p, limits, w, save, p["enabled"] and op == "poll")
                except (RPCError, StateError, ValueError, KeyError) as exc:
                    forget_confirmation(w)
                    reasons[tid] = "verify" if w.get("uncertain") else "inspect-failed"
                    if isinstance(exc, RPCError):
                        result["error"] = str(exc)
            for sid, watches in groups.items():
                watch_source(api, p, sources.get(sid), watches, command, client, rows, reasons, save)
            save()
    except (StateError, RPCError) as exc:
        result.update(error=str(exc), live=False)
    except (KeyError, TypeError, ValueError, OSError):
        result.update(error="unavailable", live=False)
    if result["error"] and any((w.get("job") or {}).get("earlyReset") for w in p["watches"].values()):
        for w in p["watches"].values():
            forget_confirmation(w)
        with contextlib.suppress(OSError):
            save()
    result["sessions"] = monitored(p, rows, reasons, sources)
    result["sessions"] += [dict(id=tid, name=title(t), watched=False,
                               status=t["status"]["type"], pending=False)
                           for tid, t in rows.items() if tid not in p["watches"]]
    if result.get("checked") and not result["error"] and sources:
        result["history"] = other_history(sources.values(), p["identity"],
                                          {row["id"] for row in result["sessions"]})
    return result


def run(command, store=None, client=Codex):
    store = store or Store()
    with store.locked() as state:
        profiles = state["profiles"]
        op, key = command.get("op", "status"), command.get("profile")
        p = next((x for x in profiles if x["id"] == key), None)
        if op == "add":
            label = command["label"].strip()[:45]
            provider = command.get("provider", "codex")
            if not label or len(profiles) >= 12 or provider not in ("codex", "claude"):
                raise StateError("invalid-profile")
            pid = uuid.uuid4().hex[:10]
            home = command.get("home")
            if provider == "claude" and not home:
                home = Path.home() / ".claude"
            if not home:
                home = store.root / "homes" / pid
                home.mkdir(mode=0o700, parents=True)
            path = Path(home).expanduser().resolve()
            if not path.is_dir() or any(a["home"] == str(path) for a in profiles):
                raise StateError("invalid-home")
            p = profile(pid, path, label, provider)
            profiles.append(p)
        elif op not in ("poll", "status"):
            if p is None:
                raise StateError("unknown-profile")
            if op in ("remove", "rebind") and any(
                    w.get("sourceProfile") == key for a in profiles for w in a["watches"].values()):
                raise StateError("source-in-use")
            if p.get("provider", "codex") != "codex":
                if op not in ("remove", "settings") or "enabled" in command or "threshold" in command:
                    raise StateError("read-only")
            if op == "settings":
                if "threshold" in command:
                    if type(command["threshold"]) != int or not 1 <= command["threshold"] <= 100:
                        raise StateError("invalid-policy")
                    p["threshold"] = command["threshold"]
                if "label" in command and command["label"].strip():
                    p["label"] = command["label"].strip()[:45]
                if "enabled" in command:
                    p["enabled"] = command["enabled"] is True
            elif op == "prompt":
                watch = p["watches"].get(command.get("thread"))
                if watch is None:
                    raise StateError("not-listed")
                # Save locally. Only a subsequent validated poll may start a turn.
                set_prompt(watch, command.get("text"), command.get("repeat", False))
            elif op == "reviewed":
                watch = p["watches"].get(command.get("thread"))
                if not watch or not command.get("reviewID") or command["reviewID"] != watch.get("reviewID"):
                    raise StateError("state-changed")
                clear_review(watch)
            elif op == "unwatch":
                p["watches"].pop(command["thread"], None)
            elif op == "remove" and key != "default":
                profiles.remove(p)  # Never delete Codex data or credentials.
            elif op == "launch":
                start_desktop(p, store.root)
            elif op == "rebind" and not p["enabled"]:
                p.pop("identity", None)
                p["watches"].clear()
            elif op not in ("watch", "watch-history", "stop"):
                raise StateError("invalid-command")
        save = lambda: store.save(state)
        save()
        results = []
        for account in profiles:
            sources = {a["id"]: a for a in profiles if a is not account
                       and a["home"] != account["home"] and a.get("provider", "codex") == "codex"}
            request = command if op == "poll" or account is p else {}
            results.append(scan(account, request, save, client, store.root, sources))
        return {"profiles": results, "selected": p["id"] if p and p in profiles else None}
