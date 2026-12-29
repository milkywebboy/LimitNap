"""Small synchronous Codex client. No credentials or conversation data are logged.

The CLI's proxy relays raw WebSocket bytes to the shared daemon's Unix socket.
A private stdio server can read persisted history but must never own a turn.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import struct
import subprocess
import time


class RPCError(Exception):
    """An error suitable for display. Never includes raw server output."""


class RPCRejected(RPCError):
    """The server explicitly rejected a request with a matching ID."""


def find_codex() -> str:
    """Support a minimal Finder PATH and standalone or app-bundled installations."""
    for name in (
        shutil.which("codex"),
        "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
        "/Applications/Codex.app/Contents/Resources/codex",
        "/opt/homebrew/bin/codex", "/usr/local/bin/codex",
    ):
        if name and os.path.isfile(name) and os.access(name, os.X_OK):
            return os.path.abspath(name)
    raise RPCError("Codex CLI was not found.")


_MAX = 16 * 1024 * 1024
_READS = frozenset({
    "initialize", "account/read", "account/rateLimits/read", "thread/loaded/list",
    "thread/list", "thread/read", "thread/turns/list", "thread/goal/get",
    "thread/queue/list",
})
_WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise RPCError("Codex timed out.")
    return seconds


class _Wire:
    """Unbuffered pipes with a single absolute deadline across notifications."""
    def __init__(self, process, websocket):
        self.input = process.stdout.fileno()
        self.output = process.stdin.fileno()
        self.buffer = bytearray()
        self.websocket = websocket
        os.set_blocking(self.input, False)
        os.set_blocking(self.output, False)

    def _write(self, data, deadline):
        view = memoryview(data)
        while view:
            if not select.select([], [self.output], [], _remaining(deadline))[1]:
                raise RPCError("Codex timed out.")
            n = os.write(self.output, view[:4096])
            if not n:
                raise RPCError("Codex closed the connection.")
            view = view[n:]

    def _more(self, deadline):
        if not select.select([self.input], [], [], _remaining(deadline))[0]:
            raise RPCError("Codex timed out.")
        part = os.read(self.input, 65536)
        if not part:
            raise RPCError("Codex closed the connection.")
        self.buffer.extend(part)

    def _take(self, size, deadline):
        while len(self.buffer) < size:
            self._more(deadline)
        chunk = self.buffer[:size]
        del self.buffer[:size]
        return bytes(chunk)

    def _until(self, sep, limit, deadline):
        while True:
            i = self.buffer.find(sep)
            if i > limit or (i < 0 and len(self.buffer) > limit):
                raise RPCError("Codex response is too large.")
            if i >= 0:
                return self._take(i + len(sep), deadline)[:i]
            self._more(deadline)

    def upgrade(self, deadline):
        key = base64.b64encode(os.urandom(16))
        self._write(
            b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
            b"Sec-WebSocket-Key: " + key + b"\r\n\r\n", deadline)
        headers = self._until(b"\r\n\r\n", 16384, deadline).split(b"\r\n")
        values = {}
        for line in headers[1:]:
            name, _, value = line.partition(b":")
            values[name.strip().lower()] = value.strip()
        # Standard RFC 6455 handshake, not a credential or a login token.
        expected = base64.b64encode(hashlib.sha1(key + _WS_GUID).digest())
        if (headers[0].split()[1:2] != [b"101"]
                or values.get(b"sec-websocket-accept") != expected
                or values.get(b"upgrade", b"").lower() != b"websocket"):
            raise RPCError("Codex did not accept the local WebSocket handshake.")

    def _frame(self, opcode, data, deadline):
        size = len(data)
        head = bytes([0x80 | opcode])
        if size < 126:
            head += bytes([0x80 | size])
        elif size <= 65535:
            head += b"\xfe" + struct.pack("!H", size)
        else:
            head += b"\xff" + struct.pack("!Q", size)
        mask = os.urandom(4)
        self._write(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)), deadline)

    def send(self, message, deadline):
        data = json.dumps(message, separators=(",", ":"), allow_nan=False).encode()
        if self.websocket:
            self._frame(1, data, deadline)
        else:
            self._write(data + b"\n", deadline)

    def receive(self, deadline):
        if not self.websocket:
            return self._until(b"\n", _MAX, deadline)
        message = bytearray()
        fragmented = False
        while True:
            first, second = self._take(2, deadline)
            final, opcode = bool(first & 128), first & 15
            if first & 112 or second & 128 or (opcode >= 8 and (not final or second > 125)):
                raise RPCError("Invalid local WebSocket frame.")
            size = second
            if size in (126, 127):
                size = int.from_bytes(self._take(2 if size == 126 else 8, deadline), "big")
            if size + len(message) > _MAX:
                raise RPCError("Codex response is too large.")
            body = self._take(size, deadline)
            if opcode == 8:
                raise RPCError("Codex closed the connection.")
            if opcode == 9:
                self._frame(10, body, deadline)
                continue
            if opcode == 10:
                continue
            if opcode != (0 if fragmented else 1):
                raise RPCError("Unexpected local WebSocket frame.")
            message.extend(body)
            if final:
                return bytes(message)
            fragmented = True


class Codex:
    """One connection per home. Use as a context manager from one thread."""
    def __init__(self, home: str, executable: str = "", socket_path=None):
        self.home = str(Path(home).expanduser().resolve())
        self.executable = executable or find_codex()
        self.socket_path = socket_path
        self.live = False
        self._proc = None
        self._wire = None
        self._id = 0

    def __enter__(self):
        if not os.path.isdir(self.home):
            raise RPCError("Codex home is missing.")
        env = dict(os.environ, CODEX_HOME=self.home)
        for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "CODEX_THREAD_ID"):
            env.pop(key, None)
        for shared in (True, False):
            try:
                args = ["proxy"] if shared else ["--listen", "stdio://"]
                if shared and self.socket_path is not None:
                    path = Path(self.socket_path)
                    if not path.is_absolute() or not path.is_socket():
                        continue
                    args += ["--sock", str(path)]
                self._proc = subprocess.Popen(
                    [self.executable, "app-server", *args], env=env,
                    cwd=self.home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, bufsize=0)
                self._wire = _Wire(self._proc, shared)
                if shared:
                    self._wire.upgrade(time.monotonic() + 3)
                hello = self.call("initialize", {
                    "clientInfo": {"name": "limitnap", "title": "LimitNap", "version": "0.5.0"},
                    "capabilities": {"experimentalApi": True},
                }, timeout=5)
                peer_home = hello.get("codexHome")
                if not isinstance(peer_home, str) or os.path.realpath(peer_home) != self.home:
                    raise RPCError("Codex home does not match this account.")
                self._wire.send({"method": "initialized"}, time.monotonic() + 3)
                self.live = shared
                return self
            except (OSError, ValueError, RPCError) as exc:
                self.close()
                if not shared:
                    if isinstance(exc, RPCError):
                        raise
                    raise RPCError("Cannot start Codex CLI.") from None

    def call(self, method, params=None, timeout=12):
        """Once only. On ambiguous I/O failure never replay a request."""
        if not self._wire:
            raise RPCError("Codex is disconnected.")
        if not self.live and (method not in _READS or
                              (method == "account/read" and (params or {}).get("refreshToken"))):
            raise RPCError("A shared Codex server is required for this action.")
        self._id += 1
        msg = {"method": method, "id": self._id}
        if params is not None:
            msg["params"] = params
        deadline = time.monotonic() + timeout
        try:
            self._wire.send(msg, deadline)
            while True:
                _remaining(deadline)
                reply = json.loads(self._wire.receive(deadline))
                if not isinstance(reply, dict):
                    raise RPCError("Invalid Codex response.")
                # Ignore events and server requests, including approvals with a matching ID.
                if ("method" not in reply and type(reply.get("id")) is int
                        and reply["id"] == self._id):
                    break
        except (ValueError, OSError, RPCError, RecursionError) as exc:
            self.close()
            if isinstance(exc, RPCError):
                raise
            raise RPCError("Cannot communicate with Codex.") from None
        error = reply.get("error")
        if "result" not in reply and isinstance(error, dict) and type(error.get("code")) is int:
            raise RPCRejected(f"Codex rejected {method} ({error['code']}).")
        if "error" in reply or not isinstance(reply.get("result"), dict):
            raise RPCError("Invalid Codex response.")
        return reply["result"]

    def close(self):
        self.live = False
        self._wire = None
        proc, self._proc = self._proc, None
        if proc is None:
            return
        proc.stdin.close()
        proc.stdout.close()
        try:
            proc.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def __exit__(self, *unused):
        self.close()
