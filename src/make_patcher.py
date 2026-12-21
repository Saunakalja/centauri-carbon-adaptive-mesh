#!/usr/bin/env python3
"""Generate the standalone patcher adaptive_patch.py from the built cave blobs."""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.join(HERE, '..', 'build')

syms = {}
for line in open(os.path.join(B, 'cave.map')):
    v, t, name = line.split()
    syms[name] = int(v, 16)

cave_a = open(os.path.join(B, 'cave_a.bin'), 'rb').read()
cave_b = open(os.path.join(B, 'cave_b.bin'), 'rb').read()

tmpl = open(os.path.join(HERE, 'adaptive_patch.tmpl.py')).read()
out = (tmpl
       .replace('@CAVE_A@', cave_a.hex())
       .replace('@CAVE_B@', cave_b.hex())
       .replace('@H1@', hex(syms['h1_stub']))
       .replace('@H2A@', hex(syms['h2a_stub']))
       .replace('@H2B@', hex(syms['h2b_stub']))
       .replace('@H3@', hex(syms['h3_stub']))
       .replace('@H4X@', hex(syms['h4x_stub']))
       .replace('@H4Y@', hex(syms['h4y_stub'])))
assert '@' not in re.sub(r'#.*', '', out).replace('"@"', ''), 'unreplaced placeholder'
dst = sys.argv[1] if len(sys.argv) > 1 else os.path.join(B, 'adaptive_patch.py')
open(dst, 'w').write(out)
print('wrote', dst)
