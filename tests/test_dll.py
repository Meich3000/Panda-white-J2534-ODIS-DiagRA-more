"""DLL tests against a scripted fake backend (no panda needed, Windows only).

Runs tests/dll_harness.ps1 in 32-bit PowerShell; the fake backend listens on 127.0.0.1:23746.
Stop any running panda backend (pythonw.exe) first - the port must be free.
    python -m unittest tests.test_dll -v
"""
import os
import re
import socket
import struct
import subprocess
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PS32 = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'SysWOW64', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
HARNESS = os.path.join(ROOT, 'tests', 'dll_harness.ps1')
DLL = os.environ.get('PANDA_J2534_TEST_DLL', os.path.join(ROOT, 'panda_j2534.dll'))
PORT = 23746
OPEN, CONNECT, CONFIG, FILTER, WRITE, READ, CLEARRX, DISCONN, CLOSE, VBATT = range(1, 11)


def frame(cid, data, flags=0, ts=0):
    return struct.pack('<IBB', cid, flags, len(data)) + data + struct.pack('<I', ts)


class FakeBackend(threading.Thread):
    """Answers the DLL protocol; read_reply = raw bytes after the status byte for READ."""

    def __init__(self, read_reply=b'', vbatt_mv=12345, read_delay=0.0):
        super().__init__(daemon=True)
        self.read_reply = read_reply
        self.read_delay = read_delay
        self.vbatt_mv = vbatt_mv
        self.cmds = []
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(('127.0.0.1', PORT))
        self.srv.listen(1)
        self.srv.settimeout(20)

    def _rx(self, c, n):
        b = b''
        while len(b) < n:
            d = c.recv(n - len(b))
            if not d:
                raise ConnectionError
            b += d
        return b

    def run(self):
        try:
            c, _ = self.srv.accept()
            while True:
                cmd = c.recv(1)
                if not cmd:
                    break
                cmd = cmd[0]
                self.cmds.append(cmd)
                if cmd == OPEN:
                    c.sendall(b'\x00\x01\x00\x00')
                elif cmd == CONNECT:
                    self._rx(c, 8); c.sendall(b'\x00')
                elif cmd == READ:
                    self._rx(c, 8)
                    if self.read_delay:
                        time.sleep(self.read_delay)
                    c.sendall(b'\x00' + self.read_reply)
                elif cmd == VBATT:
                    c.sendall(b'\x00' + struct.pack('<I', self.vbatt_mv))
                elif cmd in (CLEARRX, DISCONN):
                    c.sendall(b'\x00')
                elif cmd == CLOSE:
                    c.sendall(b'\x00'); break
                else:
                    c.sendall(b'\x01')
        except Exception:
            pass
        finally:
            self.srv.close()


def run_harness(action, num=1):
    out = subprocess.run([PS32, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', HARNESS,
                          '-Dll', DLL, '-Action', action, '-NumMsgs', str(num)],
                         capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout + out.stderr


def field(text, name):
    m = re.search(name + r'=(\S*)', text)
    return m.group(1) if m else None


@unittest.skipUnless(os.name == 'nt' and os.path.exists(PS32), 'needs Windows with 32-bit PowerShell')
class DllAgainstFakeBackend(unittest.TestCase):
    def run_case(self, action, num=1, **kw):
        fb = FakeBackend(**kw)
        fb.start()
        rc, text = run_harness(action, num)
        fb.join(10)
        return rc, text, fb

    def test_normal_read_delivers_frame(self):
        rc, text, _ = self.run_case('read', 1, read_reply=struct.pack('<I', 1) + frame(0x65F, b'\xF1\x02'))
        self.assertEqual(field(text, 'RET'), '0x0', text)
        self.assertEqual(field(text, 'ID'), '65F', text)

    def test_oversized_payload_is_rejected_not_copied(self):
        rc, text, _ = self.run_case('read', 1, read_reply=struct.pack('<I', 1) + frame(0x65F, bytes(64)))
        self.assertEqual(rc, 0, 'harness process crashed: ' + text)
        self.assertNotEqual(field(text, 'RET'), '0x0', text)
        self.assertEqual(field(text, 'NUM'), '0', text)

    def test_more_frames_than_requested_is_rejected(self):
        reply = struct.pack('<I', 3) + frame(0x700, b'\x01') + frame(0x701, b'\x02') + frame(0x702, b'\x03')
        rc, text, _ = self.run_case('read', 1, read_reply=reply)
        self.assertEqual(rc, 0, 'harness process crashed: ' + text)
        self.assertNotEqual(field(text, 'RET'), '0x0', text)
        self.assertEqual(field(text, 'NUM'), '0', text)

    def test_vbatt_comes_from_backend(self):
        rc, text, _ = self.run_case('vbatt', vbatt_mv=12345)
        self.assertEqual(field(text, 'RET'), '0x0', text)
        self.assertEqual(field(text, 'VAL'), '12345', text)

    def test_read_and_vbatt_from_two_threads_stay_in_sync(self):
        rc, text, _ = self.run_case('concurrent', 40, read_delay=0.005,
                                    read_reply=struct.pack('<I', 1) + frame(0x65F, b'\xF1\x02'))
        self.assertEqual(rc, 0, 'harness process crashed: ' + text)
        self.assertEqual(field(text, 'BAD'), '0', text)

    def test_clear_tx_does_not_clear_rx(self):
        rc, text, fb = self.run_case('cleartx')
        self.assertEqual(field(text, 'RET'), '0x0', text)
        self.assertEqual(fb.cmds.count(CLEARRX), 1, fb.cmds)


if __name__ == '__main__':
    unittest.main()
