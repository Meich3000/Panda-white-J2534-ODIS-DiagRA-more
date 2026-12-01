"""Offline regression tests for panda_j2534_backend.py (no panda needed).

Run from the repo / release folder:
    python -m unittest discover -s tests -v
"""
import importlib.util
import os
import struct
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('backend', os.path.join(ROOT, 'panda_j2534_backend.py'))
backend = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backend)


class FakeUSB:
    """Stands in for the usb1 device handle of the panda."""

    def __init__(self, rx_chunks=(), health=None, fail_write=False, fail_health=False):
        self.rx_chunks = list(rx_chunks)
        self.health = health
        self.fail_write = fail_write
        self.fail_health = fail_health
        self.written = []
        self.ctl = []

    def bulkRead(self, ep, size, timeout=0):
        if self.rx_chunks:
            return self.rx_chunks.pop(0)
        raise backend.usb1.USBErrorTimeout()

    def bulkWrite(self, ep, data, timeout=0):
        if self.fail_write:
            raise backend.usb1.USBErrorIO()
        self.written.append(bytes(data))
        return len(data)

    def controlWrite(self, rtype, req, value, index, data, timeout=0):
        self.ctl.append((req, value, index))

    def controlRead(self, rtype, req, value, index, length, timeout=0):
        if self.fail_health:
            raise backend.usb1.USBErrorIO()
        assert req == 0xd2
        return self.health


def health_with_mv(mv):
    return struct.pack('<III', 1, mv, 0) + bytes(52)


def make_bridge(usb):
    br = backend.Bridge()
    br.p = object()          # skip the real Panda() open
    br.h = usb
    br.connected = True
    br.last_hb = 1e18        # suppress heartbeats in tests
    return br


class ReadPath(unittest.TestCase):
    def test_read_keeps_frames_beyond_maxn(self):
        chunk = backend.pack_can_buffer([(0x700, b'\x01', 0, 0), (0x701, b'\x02', 0, 0)])
        br = make_bridge(FakeUSB([chunk]))
        first = br.read(1, 50)
        second = br.read(1, 50)
        self.assertEqual([m[0] for m in first], [0x700])
        self.assertEqual([m[0] for m in second], [0x701])

    def test_read_with_zero_timeout_still_polls_usb(self):
        chunk = backend.pack_can_buffer([(0x65F, b'\xF1\x02\x50\x03', 0, 0)])
        br = make_bridge(FakeUSB([chunk]))
        self.assertEqual([m[0] for m in br.read(10, 0)], [0x65F])

    def test_rx_extended_flag_comes_from_header(self):
        chunk = backend.pack_can_buffer([(0x123, b'\xAA', 0, 1)])
        br = make_bridge(FakeUSB([chunk]))
        (cid, flags, data, ts), = br.read(1, 50)
        self.assertEqual(cid, 0x123)
        self.assertEqual(flags & 0x02, 0x02)

    def test_rx_drops_frames_longer_than_classic_can(self):
        chunk = backend.pack_can_buffer([(0x700, bytes(12), 0, 0), (0x701, b'\x02', 0, 0)])
        br = make_bridge(FakeUSB([chunk]))
        self.assertEqual([m[0] for m in br.read(10, 30)], [0x701])

    def test_cfg_int_tolerates_empty_or_bad_values(self):
        self.assertEqual(backend._cfg_int({'X': ''}, 'X', 6000), 6000)
        self.assertEqual(backend._cfg_int({'X': 'abc'}, 'X', 6000), 6000)
        self.assertEqual(backend._cfg_int({'X': ' 7000 '}, 'X', 6000), 7000)
        self.assertEqual(backend._cfg_int({}, 'X', 13000), 13000)

    def test_rx_ignores_other_bus(self):
        chunk = backend.pack_can_buffer([(0x700, b'\x01', 2, 0)])
        br = make_bridge(FakeUSB([chunk]))
        self.assertEqual(br.read(1, 30), [])


class WritePath(unittest.TestCase):
    def test_tx_29bit_low_id_sets_extended_bit(self):
        usb = FakeUSB()
        br = make_bridge(usb)
        br.write(0x123, 1, b'\x01')
        h = usb.written[0]
        word = h[1] | h[2] << 8 | h[3] << 16 | h[4] << 24
        self.assertEqual(word >> 3, 0x123)
        self.assertEqual((word >> 2) & 1, 1)

    def test_tx_11bit_keeps_standard_frame(self):
        usb = FakeUSB()
        br = make_bridge(usb)
        br.write(0x6F1, 0, b'\x01')
        h = usb.written[0]
        self.assertEqual((h[1] >> 2) & 1, 0)

    def test_no_echo_when_write_fails(self):
        br = make_bridge(FakeUSB(fail_write=True))
        with self.assertRaises(Exception):
            br.write(0x6F1, 0, b'\x01')
        self.assertEqual(br.read(10, 0), [])

    def test_echo_after_successful_write(self):
        br = make_bridge(FakeUSB())
        br.write(0x6F1, 0, b'\x5F\x01')
        (cid, flags, data, ts), = br.read(10, 0)
        self.assertEqual((cid, flags & 0x01, data), (0x6F1, 0x01, b'\x5F\x01'))


class Vbatt(unittest.TestCase):
    def test_vbatt_reads_health_voltage(self):
        br = make_bridge(FakeUSB(health=health_with_mv(12345)))
        self.assertEqual(br.vbatt(), 12345)

    def test_vbatt_fallback_when_pin16_not_connected(self):
        br = make_bridge(FakeUSB(health=health_with_mv(300)))
        self.assertEqual(br.vbatt(), 13000)

    def test_vbatt_fallback_on_usb_error(self):
        br = make_bridge(FakeUSB(fail_health=True))
        self.assertEqual(br.vbatt(), 13000)


class Session(unittest.TestCase):
    def test_end_session_resets_state_and_silences_panda(self):
        usb = FakeUSB()
        br = make_bridge(usb)
        br.write(0x6F1, 0, b'\x01')
        br.rxq.append((0x65F, 0, b'\x01', 0))
        br.end_session()
        self.assertFalse(br.connected)
        self.assertEqual(br.echo_queue, [])
        self.assertEqual(br.rxq, [])
        self.assertIn((0xdc, backend.SAFETY_SILENT, 0), usb.ctl)


if __name__ == '__main__':
    unittest.main()
