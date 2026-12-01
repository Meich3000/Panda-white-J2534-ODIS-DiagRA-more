"""Panda-J2534 backend — raw-CAN bridge between the thin J2534 DLL and a comma.ai panda.

The VW D-PDU API's PduProtocolLayer.J2534.exe does ISO-TP itself and needs only raw CAN
from the J2534 driver (send / recv / config / loopback-echo). This backend provides exactly
that over a tiny binary socket protocol.

CAN I/O uses the panda USB device directly (raw bulk EP1 read / EP3 write + vendored
pack/unpack_can_buffer in the *current* comma packet format: 6-byte header + checksum),
so the CAN path does not depend on python-panda's own packet code. python-panda (pinned to
pandacan 0.0.9 for the white panda) is only used to open the device and read its identity.
pack/unpack_can_buffer are adapted from comma.ai panda (MIT) - see NOTICE.
Control requests (safety, heartbeat, CAN speed, clear) are sent via raw controlWrite;
the health packet (battery voltage) is read via controlRead.

Protocol (little-endian), request = 1 byte cmd + payload, response = 1 byte status(0=OK,1=ERR):
  OPEN 1 -> u8 hw, u8 slen, serial, u8 flen, fw
  CONNECT 2  u32 baud, u32 flags     | CONFIG 3  u8 loopback,u32 rate | FILTER 4 -> u32 id
  WRITE 5  u32 id,u8 ext,u8 len,data | READ 6  u32 max,u32 tmo -> u32 cnt, cnt*(u32 id,u8 flags,u8 len,data,u32 ts)
  CLEARRX 7 | DISCONN 8 | CLOSE 9 | VBATT 10 -> u32 mV

Config via panda_j2534.cfg next to this file (KEY=VALUE): PORT, BUS, VBATT_MIN_MV, VBATT_FALLBACK_MV.
"""
import os
import socket
import struct
import sys
import time

import usb1

# ---- config ----------------------------------------------------------------
def _load_cfg():
    cfg = {}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'panda_j2534.cfg')
    try:
        for ln in open(path, encoding='utf-8', errors='replace'):
            ln = ln.split('#', 1)[0].strip()
            if '=' in ln:
                k, v = ln.split('=', 1)
                cfg[k.strip().upper()] = v.strip()
    except OSError:
        pass
    return cfg


def _cfg_int(cfg, key, default):
    """Integer config value; empty or invalid values fall back to the default."""
    try:
        return int(str(cfg.get(key, default)).strip())
    except ValueError:
        return default


_CFG = _load_cfg()
PORT = _cfg_int(_CFG, 'PORT', int(os.environ.get('PANDA_J2534_PORT', '23746')))
BUS = _cfg_int(_CFG, 'BUS', int(os.environ.get('PANDA_J2534_BUS', '0')))
# Battery voltage: real value from the panda health packet (VIN = OBD pin 16).
# Below VBATT_MIN_MV (pin 16 not connected, e.g. direct CAN connection) report the fallback.
VBATT_MIN_MV = _cfg_int(_CFG, 'VBATT_MIN_MV', 6000)
VBATT_FALLBACK_MV = _cfg_int(_CFG, 'VBATT_FALLBACK_MV', 13000)

OPEN, CONNECT, CONFIG, FILTER, WRITE, READ, CLEARRX, DISCONN, CLOSE, VBATT = range(1, 11)

# ---- panda USB constants / current CAN packet format -----------------------
REQ_OUT = usb1.ENDPOINT_OUT | usb1.TYPE_VENDOR | usb1.RECIPIENT_DEVICE   # 0x40
REQ_IN = usb1.ENDPOINT_IN | usb1.TYPE_VENDOR | usb1.RECIPIENT_DEVICE     # 0xc0
HEALTH_REQ = 0xd2           # firmware 7c84475: struct health_t (packed), voltage_pkt = bytes 4..7
EP_CAN_READ = 1
EP_CAN_WRITE = 3
SAFETY_SILENT = 0
SAFETY_ALLOUTPUT = 17
DLC_TO_LEN = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]
LEN_TO_DLC = {n: i for i, n in enumerate(DLC_TO_LEN)}
HEAD = 6


def _checksum(d):
    r = 0
    for b in d:
        r ^= b
    return r


def pack_can_buffer(arr):
    """arr = [(address, data_bytes, bus, extended)] -> one bytearray (comma format)."""
    out = bytearray()
    for address, dat, bus, extended in arr:
        extended = 1 if (extended or address >= 0x800) else 0
        dlc = LEN_TO_DLC[len(dat)]
        h = bytearray(HEAD)
        word = (address << 3) | (extended << 2)
        h[0] = (dlc << 4) | (bus << 1)
        h[1] = word & 0xFF
        h[2] = (word >> 8) & 0xFF
        h[3] = (word >> 16) & 0xFF
        h[4] = (word >> 24) & 0xFF
        h[5] = _checksum(h[:5] + dat)
        out.extend(h)
        out.extend(dat)
    return out


def unpack_can_buffer(dat):
    """-> (list of (address, data, bus, extended), leftover). bus>=128 = returned/rejected echo."""
    ret = []
    while len(dat) >= HEAD:
        dlc = dat[0] >> 4
        data_len = DLC_TO_LEN[dlc]
        if data_len > len(dat) - HEAD:
            break
        header = dat[:HEAD]
        bus = (header[0] >> 1) & 0x7
        address = (header[4] << 24 | header[3] << 16 | header[2] << 8 | header[1]) >> 3
        if (header[1] >> 1) & 0x1:
            bus += 128      # returned (our own TX echo)
        if header[1] & 0x1:
            bus += 192      # rejected
        if _checksum(dat[:HEAD + data_len]) != 0:
            dat = dat[1:]   # resync on bad checksum
            continue
        extended = (header[1] >> 2) & 0x1
        ret.append((address, bytes(dat[HEAD:HEAD + data_len]), bus, extended))
        dat = dat[HEAD + data_len:]
    return ret, dat


_LOGF = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'panda_j2534_backend.log')


def log(*a):
    msg = '[panda-j2534 %.3f] %s' % (time.time(), ' '.join(str(x) for x in a))
    try:
        print(msg, file=sys.stderr, flush=True)
    except Exception:
        pass
    try:
        with open(_LOGF, 'a', encoding='utf-8') as f:
            f.write(msg + '\n')
    except Exception:
        pass


class Bridge:
    def __init__(self):
        self.p = None
        self.h = None             # usb1 device handle
        self.bus = BUS
        self.connected = False
        self.rxbuf = b''
        self.rxq = []             # decoded RX frames not yet delivered: (id, flags, data, ts)
        self.echo_queue = []
        self.last_hb = 0.0
        self.next_filter = 0x3000

    def _open(self):
        if self.p is None:
            from panda import Panda
            self.p = Panda()
            self.h = getattr(self.p, '_handle', None) or getattr(self.p, 'handle', None)
            log('panda open', self.p.get_serial())
        return self.p

    def _ctl(self, request, value, index=0):
        self.h.controlWrite(REQ_OUT, request, value, index, b'')

    def _hb(self):
        if not self.connected or self.h is None:
            return
        now = time.time()
        if now - self.last_hb < 0.4:
            return
        self.last_hb = now
        try:
            self._ctl(0xf3, 1, 0)        # send_heartbeat(engaged=1)
        except Exception as e:
            log('heartbeat failed', e)

    def open(self):
        p = self._open()
        hw = p.get_type()
        hw_type = hw[0] if isinstance(hw, (bytes, bytearray)) else int(hw)
        try:
            serial = p.get_serial()[0]
        except Exception:
            serial = ''
        if isinstance(serial, bytes):
            serial = serial.decode(errors='replace')
        try:
            fw = p.get_version()
        except Exception:
            fw = 'panda'
        if isinstance(fw, bytes):
            fw = fw.decode(errors='replace')
        return struct.pack('<B', hw_type) + _pstr(serial) + _pstr(fw)

    def connect(self, baud, flags):
        self._open()
        try:
            self._ctl(0xde, self.bus, int((baud // 1000) * 10))   # set_can_speed_kbps
        except Exception as e:
            log('set_can_speed failed', e)
        self._ctl(0xdc, SAFETY_ALLOUTPUT, 0)             # safety ALL_OUTPUT (arm TX)
        try:
            self._ctl(0xf3, 1, 0)                         # first heartbeat
            self.last_hb = time.time()
        except Exception as e:
            log('initial heartbeat failed', e)
        self._clear()
        self.connected = True
        log('connect bus', self.bus, 'baud', baud, 'flags', hex(flags))

    def config(self, loopback, data_rate):
        if self.h and data_rate:
            try:
                self._ctl(0xde, self.bus, int((data_rate // 1000) * 10))
            except Exception as e:
                log('cfg speed failed', e)
        log('config loopback', loopback, 'data_rate', data_rate)

    def _clear(self):
        self.echo_queue.clear()
        self.rxq.clear()
        self.rxbuf = b''
        try:
            self._ctl(0xf1, 0xFFFF, 0)                    # can_clear(all)
        except Exception:
            pass
        # drain any pending USB rx
        try:
            while True:
                d = self.h.bulkRead(EP_CAN_READ, 16384, timeout=5)
                if not d:
                    break
        except Exception:
            pass

    def write(self, can_id, ext, data):
        self._open()
        self._hb()
        ext = 1 if ext else 0
        try:
            self.h.bulkWrite(EP_CAN_WRITE, bytes(pack_can_buffer([(can_id, bytes(data), self.bus, ext)])), timeout=100)
            log('TX %X' % can_id, bytes(data).hex(), 'bus', self.bus)
        except Exception as e:
            log('bulkWrite failed id=%X:' % can_id, e)
            raise
        # loopback echo only for frames that were really handed to the panda
        self.echo_queue.append((can_id, 0x01 | (0x02 if ext else 0), bytes(data)))

    def _poll_usb(self):
        """One bulkRead; decoded frames for our bus go to self.rxq. Returns True if data came in."""
        try:
            dat = self.h.bulkRead(EP_CAN_READ, 16384, timeout=20)
        except usb1.USBErrorTimeout:
            return False
        except Exception as e:
            log('bulkRead failed', e)
            return False
        if not dat:
            return False
        msgs, self.rxbuf = unpack_can_buffer(self.rxbuf + bytes(dat))
        now = int(time.time() * 1e6) & 0xFFFFFFFF
        for addr, d, bus, extended in msgs:
            if bus >= 128:                       # panda's own TX echo / rejected -> drop
                continue
            if bus != self.bus:
                continue
            if len(d) > 8:                       # white panda = classic CAN; DLC>8 is garbage
                continue
            self.rxq.append((addr, 0x02 if extended else 0, d, now))
        return True

    def read(self, maxn, timeout_ms):
        out = []
        while self.echo_queue and len(out) < maxn:
            cid, flags, d = self.echo_queue.pop(0)
            out.append((cid, flags, d, int(time.time() * 1e6) & 0xFFFFFFFF))
        deadline = time.time() + timeout_ms / 1000.0
        polled = False
        while True:
            while self.rxq and len(out) < maxn:
                out.append(self.rxq.pop(0))
            if len(out) >= maxn or (polled and time.time() >= deadline):
                break
            self._hb()
            got = self._poll_usb()          # always poll USB at least once (timeout 0 = poll)
            polled = True
            if not got and time.time() < deadline:
                time.sleep(0.002)
        return out

    def vbatt(self):
        """Battery voltage in mV from the health packet; fallback if pin 16 is not connected."""
        try:
            h = self.h.controlRead(REQ_IN, HEALTH_REQ, 0, 0, 64, timeout=100)
            mv = struct.unpack_from('<I', bytes(h), 4)[0]
        except Exception as e:
            log('vbatt read failed, fallback', e)
            return VBATT_FALLBACK_MV
        if mv < VBATT_MIN_MV:
            return VBATT_FALLBACK_MV
        return mv

    def clearrx(self):
        self._clear()

    def disconnect(self):
        self.connected = False
        if self.h is not None:
            try:
                self._ctl(0xdc, SAFETY_SILENT, 0)        # back to SILENT (no TX)
            except Exception:
                pass
        log('disconnect')

    def end_session(self):
        """Client gone (normal or crash): silence the panda and drop all buffered state."""
        self.disconnect()
        self.echo_queue.clear()
        self.rxq.clear()
        self.rxbuf = b''

    def close(self):
        self.disconnect()


def _pstr(s):
    b = (s or '').encode(errors='replace')[:255]
    return struct.pack('<B', len(b)) + b


def _recv_all(conn, n):
    buf = b''
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError('peer closed')
        buf += chunk
    return buf


def handle(conn, br):
    while True:
        cmd = conn.recv(1)
        if not cmd:
            return
        cmd = cmd[0]
        try:
            if cmd == OPEN:
                conn.sendall(b'\x00' + br.open())
            elif cmd == CONNECT:
                baud, flags = struct.unpack('<II', _recv_all(conn, 8))
                br.connect(baud, flags)
                conn.sendall(b'\x00')
            elif cmd == CONFIG:
                lb = _recv_all(conn, 1)[0]
                (dr,) = struct.unpack('<I', _recv_all(conn, 4))
                br.config(lb, dr)
                conn.sendall(b'\x00')
            elif cmd == FILTER:
                br.next_filter += 1
                conn.sendall(b'\x00' + struct.pack('<I', br.next_filter))
            elif cmd == WRITE:
                cid, ext, ln = struct.unpack('<IBB', _recv_all(conn, 6))
                data = _recv_all(conn, ln) if ln else b''
                br.write(cid, ext, data)
                conn.sendall(b'\x00')
            elif cmd == READ:
                maxn, tmo = struct.unpack('<II', _recv_all(conn, 8))
                msgs = br.read(min(maxn, 256), min(tmo, 2000))
                resp = struct.pack('<I', len(msgs))
                for cid, flags, data, ts in msgs:
                    resp += struct.pack('<IBB', cid, flags, len(data)) + data + struct.pack('<I', ts)
                conn.sendall(b'\x00' + resp)
            elif cmd == CLEARRX:
                br.clearrx()
                conn.sendall(b'\x00')
            elif cmd == DISCONN:
                br.disconnect()
                conn.sendall(b'\x00')
            elif cmd == CLOSE:
                br.close()
                conn.sendall(b'\x00')
                return
            elif cmd == VBATT:
                conn.sendall(b'\x00' + struct.pack('<I', br.vbatt()))
            else:
                conn.sendall(b'\x01')
        except Exception as e:
            import traceback
            log('cmd', cmd, 'EXCEPTION', e, traceback.format_exc())
            try:
                conn.sendall(b'\x01')
            except Exception:
                return


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', PORT))
    srv.listen(1)
    log('listening on 127.0.0.1:%d  bus=%d vbatt_min=%d fallback=%d'
        % (PORT, BUS, VBATT_MIN_MV, VBATT_FALLBACK_MV))
    br = Bridge()
    while True:
        conn, _ = srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        log('client connected')
        try:
            handle(conn, br)
        except Exception as e:
            log('conn closed', e)
        finally:
            conn.close()
            br.end_session()


if __name__ == '__main__':
    main()
