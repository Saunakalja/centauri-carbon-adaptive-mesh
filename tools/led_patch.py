#!/usr/bin/env python3
"""
Optional: toolhead LED (led1) and chamber light (led2) on at power-on, OC v0.3.0 /app/app.

Usage:  python3 led_patch.py <input app> <output app>

PrinterPWMLED's constructor sets every PWM LED pin's start value from a shared
double literal 0.0 (file offset 0x176f10, VA 0x186f10). This changes it to 1.0, so
all [led ...] PWM pins start fully on. It can be applied before or after
adaptive_patch.py; the two patches touch different bytes.

Also add to /board-resource/user_printer.cfg (keeps the firmware's remembered
colour in step, so the first SET_LED ... RED=0 after boot turns the light off):

    [led led1]
    initial_RED : 1

    [led led2]
    initial_RED : 1
"""
import hashlib, sys

OFF = 0x176f10
OLD = bytes(8)
NEW = bytes.fromhex('000000000000f03f')   # little-endian double 1.0


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    d = bytearray(open(src, 'rb').read())
    print('input  %s sha256 %s' % (src, hashlib.sha256(d).hexdigest()))
    if d[:4] != b'\x7fELF' or len(d) < OFF + 8:
        sys.exit('ERROR: not the expected ELF file (nothing written)')
    if d[OFF:OFF + 8] == NEW:
        sys.exit('ERROR: LED patch is already applied (nothing written)')
    if d[OFF:OFF + 8] != OLD:
        sys.exit('ERROR: unexpected bytes at 0x%x, not OC 0.3.0? (nothing written)' % OFF)
    d[OFF:OFF + 8] = NEW
    open(dst, 'wb').write(d)
    print('output %s sha256 %s' % (dst, hashlib.sha256(d).hexdigest()))


if __name__ == '__main__':
    main()
