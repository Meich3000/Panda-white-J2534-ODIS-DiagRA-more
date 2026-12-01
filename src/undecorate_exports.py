"""Rename decorated stdcall PE exports (_Name@N) to undecorated (Name) in place.

TinyCC exports stdcall functions as `_PassThruOpen@8`; the VW layer does
GetProcAddress("PassThruOpen"). This rewrites the export-name strings in the DLL
(shorter, so it fits; AddressOfNames RVAs stay valid). 32-bit PE only.
"""
import struct
import sys


def rva2off(secs, rva):
    for va, vs, raw, rs in secs:
        if va <= rva < va + max(vs, rs):
            return raw + (rva - va)
    return None


def main(path):
    d = bytearray(open(path, 'rb').read())
    pe = struct.unpack_from('<I', d, 0x3C)[0]
    assert d[pe:pe+4] == b'PE\0\0'
    nsec = struct.unpack_from('<H', d, pe + 6)[0]
    optsz = struct.unpack_from('<H', d, pe + 20)[0]
    opt = pe + 24
    exp_rva, exp_sz = struct.unpack_from('<II', d, opt + 96 + 0 * 8)  # data dir[0] = export
    secs = []
    o = opt + optsz
    for _ in range(nsec):
        vs, va, rs, raw = struct.unpack_from('<IIII', d, o + 8)
        secs.append((va, vs, raw, rs))
        o += 40
    eo = rva2off(secs, exp_rva)
    n_names = struct.unpack_from('<I', d, eo + 24)[0]
    names_rva = struct.unpack_from('<I', d, eo + 32)[0]
    names_off = rva2off(secs, names_rva)
    renamed = []
    for i in range(n_names):
        nr = struct.unpack_from('<I', d, names_off + 4 * i)[0]
        no = rva2off(secs, nr)
        end = d.index(b'\0', no)
        old = d[no:end].decode('latin-1')
        new = old
        if new.startswith('_'):
            new = new[1:]
        if '@' in new:
            new = new.split('@')[0]
        if new != old:
            assert len(new) <= len(old)
            d[no:no + len(old) + 1] = (new + '\0').ljust(len(old) + 1, '\0').encode('latin-1')
            renamed.append((old, new))
    open(path, 'wb').write(d)
    print("umbenannt:", len(renamed))
    for a, b in renamed:
        print("  %-28s -> %s" % (a, b))


if __name__ == '__main__':
    main(sys.argv[1])
