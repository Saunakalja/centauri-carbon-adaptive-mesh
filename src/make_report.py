#!/usr/bin/env python3
"""Change report: every changed byte of the patched app, with disassembly."""
import hashlib, struct, subprocess, sys
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

orig_p, new_p, elf_p, out_p = sys.argv[1:5]
a = open(orig_p, 'rb').read()
b = open(new_p, 'rb').read()
md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
L = []
L.append('Adaptive bed mesh patch - change report')
L.append('=' * 40)
L.append('original: %s  sha256 %s' % (orig_p.split('/')[-1], hashlib.sha256(a).hexdigest()))
L.append('patched : %s  sha256 %s' % (new_p.split('/')[-1], hashlib.sha256(b).hexdigest()))
L.append('size    : %d / %d bytes' % (len(a), len(b)))
diff = [i for i in range(len(a)) if a[i] != b[i]]
# group into ranges
ranges = []
for i in diff:
    if ranges and i - ranges[-1][1] <= 16:
        ranges[-1][1] = i
    else:
        ranges.append([i, i])
L.append('changed : %d bytes in %d ranges' % (len(diff), len(ranges)))
L.append('')
L.append('1. Hooks and header (file offset / address: before -> after)')
L.append('-' * 60)
cave_ranges = []
for lo, hi in ranges:
    if hi - lo < 16:
        lo4 = lo & ~3
        if lo4 < 0x100:
            ob, nb = struct.unpack_from('<I', a, lo4)[0], struct.unpack_from('<I', b, lo4)[0]
            L.append('file 0x%06x  ELF program header 4 (PT_LOAD RW) p_memsz: 0x%x -> 0x%x' % (lo4, ob, nb))
            L.append('              (bss end 0x%x -> 0x%x, same 4 KiB page; new state at 0x42ce90..0x42ceb8)'
                     % (0x3e2000 + ob, 0x3e2000 + nb))
            continue
        va = lo4 + 0x10000
        for k in range(lo4, (hi | 3) + 1, 4):
            va = k + 0x10000
            oi = next(md.disasm(a[k:k + 4], va))
            ni = next(md.disasm(b[k:k + 4], va))
            L.append('VA 0x%06x  %s  %-6s %-28s ->  %s  %s %s' % (va, a[k:k+4][::-1].hex(), oi.mnemonic, oi.op_str,
                                                             b[k:k+4][::-1].hex(), ni.mnemonic, ni.op_str))
    else:
        cave_ranges.append((lo, hi))
L.append('')
L.append('2. New code in previously empty areas (were all zero bytes)')
L.append('-' * 60)
for lo, hi in cave_ranges:
    L.append('VA 0x%06x..0x%06x (%d bytes), zero before: %s' % (lo + 0x10000, hi + 0x10000 + 1, hi - lo + 1,
                                                              not any(a[lo:hi + 1])))
L.append('')
dis = subprocess.run(['llvm-objdump', '-d', '--triple=armv7a', '-z', '--no-print-imm-hex', elf_p],
                     capture_output=True, text=True, check=True).stdout
L.append(dis)
L.append('3. Strings (rodata in cave B)')
L.append('-' * 60)
strs = subprocess.run(['llvm-objdump', '-s', '-j', '.cave_b', elf_p], capture_output=True, text=True, check=True).stdout
L.append(strs)
open(out_p, 'w').write('\n'.join(L))
print('report:', out_p, len(diff), 'bytes,', len(ranges), 'ranges')
