"""Transport tests with local pipes and a disposable stand-in CLI."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from limitnap.rpc import Codex, RPCError, RPCRejected, _Wire


# The fake CLI deliberately mixes notifications, client requests, and replies.
CLI = r'''
import json, os, sys, time
if 'proxy' in sys.argv:
    sys.exit(1)
home = os.environ['CODEX_HOME']
for line in sys.stdin:
    message = json.loads(line)
    req = message.get('id')
    method = message['method']
    if req is None:
        continue
    print(json.dumps({'method': 'thread/started', 'params': {}}))
    print(json.dumps({'id': req, 'method': 'item/commandExecution/requestApproval'}))
    print(json.dumps({'id': req + 100, 'result': {'unsafe': True}}))
    if method == 'initialize':
        peer = '/' if os.path.exists(home + '/wrong-home') else home
        result = {'codexHome': peer}
    elif method == 'account/read':
        result = {'home': home, 'key': os.environ.get('CODEX_API_KEY') is not None}
    elif method == 'thread/list':
        print(json.dumps({'id': req, 'error': {'code': -42, 'message': 'DO NOT ECHO'}}), flush=True)
        continue
    elif method == 'thread/read':
        time.sleep(10)
    elif method == 'thread/goal/get':
        print('malformed DO NOT ECHO', flush=True)
        continue
    else:
        result = {}
    print(json.dumps({'id': req, 'result': result}), flush=True)
'''


class RPCTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        exe = self.home / 'codex'
        exe.write_text('#!' + sys.executable + '\n' + CLI)
        exe.chmod(0o700)
        self.client = Codex(str(self.home), str(exe))

    def test_fallback_ignores_notifications_and_is_read_only(self):
        with self.client as client:
            self.assertFalse(client.live)
            self.assertEqual(client.call('account/read', {'refreshToken': False}),
                             {'home': str(self.home), 'key': False})
            for method in ('turn/start', 'thread/resume', 'turn/interrupt',
                           'thread/queue/add', 'account/rateLimitResetCredit/consume'):
                with self.assertRaisesRegex(RPCError, 'shared'):
                    client.call(method, {})
            with self.assertRaisesRegex(RPCError, 'shared'):
                client.call('account/read', {'refreshToken': True})
        with self.assertRaisesRegex(RPCError, 'disconnected'):
            self.client.call('account/read')

    def test_mismatched_home_is_rejected(self):
        (self.home / 'wrong-home').touch()
        with self.assertRaisesRegex(RPCError, 'does not match'):
            with self.client:
                self.fail('Should not connect')

    def test_error_does_not_leak_server_output(self):
        with self.client as client:
            with self.assertRaisesRegex(RPCRejected, r'^Codex rejected thread/list \(-42\)\.$'):
                client.call('thread/list')
            with self.assertRaisesRegex(RPCError, r'^Cannot communicate with Codex\.$') as caught:
                client.call('thread/goal/get')
            self.assertNotIsInstance(caught.exception, RPCRejected)

    def test_timeout_closes_transport(self):
        with self.client as client:
            started = time.monotonic()
            with self.assertRaisesRegex(RPCError, 'timed out'):
                client.call('thread/read', timeout=0.05)
            self.assertLess(time.monotonic() - started, 3)
            with self.assertRaisesRegex(RPCError, 'disconnected'):
                client.call('account/read')


class WebSocketTests(unittest.TestCase):
    def run_wire(self, code):
        proc = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.stdin.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return _Wire(proc, True)

    def test_proxy_handshake_fragmented_reply_and_ping(self):
        wire = self.run_wire(r'''
import base64, hashlib, json, sys
source, out = sys.stdin.buffer, sys.stdout.buffer
for line in source:
    if line.lower().startswith(b'sec-websocket-key:'):
        key = line.split(b':', 1)[1].strip()
    if not line.strip():
        break
accept = base64.b64encode(hashlib.sha1(key + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
out.write(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
          b'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
out.flush()
def read_frame(opcode):
    first, second = source.read(2)
    assert first == 128 + opcode and second & 128
    n = second & 127
    if n >= 126:
        n = int.from_bytes(source.read(2 if n == 126 else 8), 'big')
    mask = source.read(4)
    return bytes(b ^ mask[i % 4] for i, b in enumerate(source.read(n)))
for length in (1, 130, 65536):
    assert json.loads(read_frame(1)) == {'x': 'a' * length}
out.write(b'\x01\x02ab\x89\x02hi')
out.flush()
assert read_frame(10) == b'hi'
out.write(b'\x80\x02cd')
''')
        deadline = time.monotonic() + 5
        wire.upgrade(deadline)
        for size in (1, 130, 65536):
            wire.send({'x': 'a' * size}, deadline)
        self.assertEqual(wire.receive(deadline), b'abcd')

    def test_bad_handshake(self):
        wire = self.run_wire("input(); print('HTTP/1.1 101 Switching Protocols\\r\\n\\r\\n')")
        with self.assertRaisesRegex(RPCError, 'handshake'):
            wire.upgrade(time.monotonic() + 2)
