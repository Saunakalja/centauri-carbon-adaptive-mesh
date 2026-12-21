#!/usr/bin/env python3
"""
Adaptive bed mesh patch for OpenCentauri v0.3.0 /app/app (Elegoo Centauri Carbon, 1.1.40).

Usage:  python3 adaptive_patch.py <input app> <output app>

Adds BED_MESH_CALIBRATE ADAPTIVE=1 MESH_MIN=x,y MESH_MAX=x,y PROBE_COUNT=n,m.
The input must be OC 0.3.0 /app/app (sha256 515d4d42...) or a copy that differs
only elsewhere (for example the toolhead LED patch, sha256 a11b2a3c...). Every
byte that is changed is checked first; nothing is written if any check fails.
"""
import hashlib, struct, sys

CAVE_A_VA = 0x391fa0
CAVE_A_END = 0x392590
CAVE_B_VA = 0x392750
CAVE_B_END = 0x392de0
CAVE_A = bytes.fromhex('@CAVE_A@')
CAVE_B = bytes.fromhex('@CAVE_B@')

# (name, site VA, original instruction word, 'b' or 'bl', stub VA)
HOOKS = [
    ('H1  cmd_BED_MESH_CALIBRATE entry', 0x1051f8, 0xe92d4ff0, 'b',  @H1@),
    ('H2a update_config decision',       0x1050dc, 0xe3560000, 'b',  @H2A@),
    ('H2b update_config update path',    0x104fac, 0xebffd1f9, 'bl', @H2B@),
    ('H3  probe_finalize save_profile',  0x104578, 0xe59b30c4, 'b',  @H3@),
    ('H4x probe_finalize x-axis check',  0x104464, 0xe3001e80, 'b',  @H4X@),
    ('H4y probe_finalize y-axis check',  0x104638, 0xe59d1084, 'b',  @H4Y@),
]

# second PT_LOAD (RW): p_memsz grows to make room for the patch state at 0x42ce90
PHDR_RW_MEMSZ_OFF = 52 + 4 * 32 + 20
MEMSZ_OLD = 0x4ae8c
MEMSZ_NEW = 0x4aec0

KNOWN_INPUTS = {
    '515d4d42e811981578e7fa2755efef149498d228ff380c285ee1e83fda7ca907': 'OC 0.3.0 original',
    'a11b2a3c97f82a675b461a70aa0efd2b1ba2fb02003aca77dd7160e90b5ddde3': 'OC 0.3.0 + toolhead LED patch',
}


def die(msg):
    sys.exit('ERROR: ' + msg + ' (nothing written)')


def off(va):
    if not 0x10000 <= va < 0x10000 + 0x3c150c:
        die('address %#x outside the code segment' % va)
    return va - 0x10000


def branch(site, target, link):
    delta = target - (site + 8)
    if delta % 4 or not -(1 << 25) <= delta < (1 << 25):
        die('branch %#x -> %#x out of range' % (site, target))
    return (0xeb000000 if link else 0xea000000) | ((delta >> 2) & 0xffffff)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    data = bytearray(open(src, 'rb').read())
    h = hashlib.sha256(data).hexdigest()
    print('input  %s sha256 %s (%s)' % (src, h, KNOWN_INPUTS.get(h, 'unknown build')))

    # ELF header and the two PT_LOAD segments must be exactly those of OC 0.3.0
    if data[:4] != b'\x7fELF' or data[4] != 1 or data[5] != 1 or struct.unpack_from('<HH', data, 16) != (2, 40):
        die('not a 32-bit little-endian ARM executable')
    if struct.unpack_from('<I', data, 28)[0] != 52 or struct.unpack_from('<HH', data, 42) != (32, 8):
        die('unexpected program header table')
    loads = []
    for i in range(struct.unpack_from('<H', data, 44)[0]):
        p = struct.unpack_from('<8I', data, 52 + 32 * i)
        if p[0] == 1:
            loads.append(p)
    if loads != [(1, 0, 0x10000, 0x10000, 0x3c150c, 0x3c150c, 5, 0x10000),
                 (1, 0x3c2000, 0x3e2000, 0x3e2000, 0x2bb4, MEMSZ_OLD, 6, 0x10000)]:
        die('program headers differ from OC 0.3.0 (already patched?)')

    for name, site, orig, kind, stub in HOOKS:
        cur = struct.unpack_from('<I', data, off(site))[0]
        if cur != orig:
            die('%s at %#x is %08x, expected %08x' % (name, site, cur, orig))
    for va, end, blob in ((CAVE_A_VA, CAVE_A_END, CAVE_A), (CAVE_B_VA, CAVE_B_END, CAVE_B)):
        if len(blob) > end - va:
            die('code does not fit at %#x' % va)
        if any(data[off(va):off(end)]):
            die('area %#x..%#x is not empty' % (va, end))

    # apply
    for va, blob in ((CAVE_A_VA, CAVE_A), (CAVE_B_VA, CAVE_B)):
        data[off(va):off(va) + len(blob)] = blob
    for name, site, orig, kind, stub in HOOKS:
        struct.pack_into('<I', data, off(site), branch(site, stub, kind == 'bl'))
    struct.pack_into('<I', data, PHDR_RW_MEMSZ_OFF, MEMSZ_NEW)

    open(dst, 'wb').write(data)
    print('output %s sha256 %s' % (dst, hashlib.sha256(data).hexdigest()))
    for name, site, orig, kind, stub in HOOKS:
        print('  %-36s %#x: %08x -> %s %#x' % (name, site, orig, kind, stub))
    print('  code %d + %d bytes at %#x and %#x, RW MemSiz %#x -> %#x' %
          (len(CAVE_A), len(CAVE_B), CAVE_A_VA, CAVE_B_VA, MEMSZ_OLD, MEMSZ_NEW))


if __name__ == '__main__':
    main()
