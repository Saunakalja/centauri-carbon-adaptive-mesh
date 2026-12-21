"""Small Unicorn harness that runs code of the real (patched) /app/app.

PLT calls (libc/libstdc++) are implemented in Python; selected binary functions
can be replaced by Python hooks. Anything unexpected stops the test.
"""
import math, os, re, struct, subprocess
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_INVALID
from unicorn.arm_const import *

RX_VA, RX_SIZE = 0x10000, 0x3c150c
RW_VA, RW_FILE_OFF, RW_FILESZ = 0x3e2000, 0x3c2000, 0x2bb4
HEAP, HEAP_SIZE = 0x50000000, 0x1000000
STACK, STACK_SIZE = 0x60000000, 0x100000
MAGIC = 0x70000000          # return address that ends a run
CB_ADDR = 0x70000800        # fake UI probe-state callback
CB_TABLE = 0x3e59dc
STATE = 0x42ce90
BX_LR = 0xe12fff1e


class Stop(Exception):
    pass


def page_up(x):
    return (x + 0xfff) & ~0xfff


class Emu:
    def __init__(self, app_path):
        data = open(app_path, 'rb').read()
        memsz = struct.unpack_from('<I', data, 52 + 4 * 32 + 20)[0]
        self.memsz = memsz
        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc = uc
        uc.mem_map(RX_VA, page_up(RX_SIZE))
        uc.mem_write(RX_VA, data[:RX_SIZE])
        uc.mem_map(RW_VA, page_up(memsz))
        uc.mem_write(RW_VA, data[RW_FILE_OFF:RW_FILE_OFF + RW_FILESZ])
        self.rw_end = RW_VA + memsz
        uc.mem_map(HEAP, HEAP_SIZE)
        uc.mem_map(STACK, STACK_SIZE)
        uc.mem_map(MAGIC, 0x2000)
        # enable VFP
        uc.reg_write(UC_ARM_REG_C1_C0_2, uc.reg_read(UC_ARM_REG_C1_C0_2) | (0xf << 20))
        uc.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
        self.heap_next = HEAP + 0x100
        self.plt = {}
        # PLT entry names: GNU objdump synthesises <name@plt> labels for the stripped binary
        objdump = os.environ.get('OBJDUMP', 'arm-linux-gnueabihf-objdump')
        plt_dis = subprocess.run([objdump, '-d', '-j', '.plt', app_path],
                                 capture_output=True, text=True, check=True).stdout
        for line in plt_dis.splitlines():
            m = re.match(r'^([0-9a-f]{8}) <(.+)@plt>:', line)
            if m:
                self.plt[int(m.group(1), 16)] = m.group(2)
        self.plt_lo, self.plt_hi = min(self.plt), max(self.plt) + 12
        for a in self.plt:                    # every PLT entry returns at once; Python does the work
            uc.mem_write(a, struct.pack('<I', BX_LR))
        uc.mem_write(CB_ADDR, struct.pack('<I', BX_LR))
        self.hooks = {}        # addr -> python function(emu) ; returns to lr
        self.stops = set()     # addresses where a run ends
        self.log = []          # printed text
        self.calls = []        # (name, info)
        self.insns = 0
        self.max_insns = 2_000_000
        uc.hook_add(UC_HOOK_CODE, self._on_code)
        uc.hook_add(UC_HOOK_MEM_INVALID, self._on_bad_mem)
        self.stopped_at = None
        self.error = None
        self.redirect = None

    # ---- memory helpers ----
    def r32(self, a): return struct.unpack('<I', self.uc.mem_read(a, 4))[0]
    def w32(self, a, v): self.uc.mem_write(a, struct.pack('<I', v & 0xffffffff))
    def rdbl(self, a): return struct.unpack('<d', self.uc.mem_read(a, 8))[0]
    def wdbl(self, a, v): self.uc.mem_write(a, struct.pack('<d', v))
    def rbytes(self, a, n): return bytes(self.uc.mem_read(a, n))
    def wbytes(self, a, b): self.uc.mem_write(a, bytes(b))

    def cstr(self, a, maxlen=4096):
        out = b''
        while len(out) < maxlen:
            c = self.uc.mem_read(a + len(out), 1)
            if c == b'\0':
                break
            out += bytes(c)
        return out.decode('latin-1')

    def malloc(self, n):
        a = (self.heap_next + 7) & ~7
        self.heap_next = a + max(n, 1) + 8
        self.uc.mem_write(a, b'\xcd' * max(n, 1))   # poison: catches use of uninitialised memory
        return a

    def reg(self, r): return self.uc.reg_read(r)
    def setreg(self, r, v): self.uc.reg_write(r, v & 0xffffffff)

    # std::string (cxx11) helpers
    def make_string(self, at, s):
        b = s.encode('latin-1')
        if len(b) <= 15:
            p = at + 8
        else:
            p = self.malloc(len(b) + 1)
            self.w32(at + 8, len(b))
        self.w32(at, p)
        self.w32(at + 4, len(b))
        self.wbytes(p, b + b'\0')

    def read_string(self, at):
        p, n = self.r32(at), self.r32(at + 4)
        return self.rbytes(p, n).decode('latin-1')

    def make_vec_doubles(self, at, vals):
        p = self.malloc(8 * len(vals))
        for i, v in enumerate(vals):
            self.wdbl(p + 8 * i, v)
        self.w32(at, p)
        self.w32(at + 4, p + 8 * len(vals))
        self.w32(at + 8, p + 8 * len(vals))

    def read_vec_doubles(self, at):
        b, e = self.r32(at), self.r32(at + 4)
        return [self.rdbl(b + 8 * i) for i in range((e - b) // 8)]

    # ---- run ----
    def call(self, addr, args=(), sp=None, regs=None, until=None):
        uc = self.uc
        sp = sp if sp is not None else STACK + STACK_SIZE - 0x1000
        uc.reg_write(UC_ARM_REG_SP, sp)
        for i, a in enumerate(args):
            uc.reg_write(UC_ARM_REG_R0 + i, a & 0xffffffff)
        for r, v in (regs or {}).items():
            uc.reg_write(r, v & 0xffffffff)
        uc.reg_write(UC_ARM_REG_LR, MAGIC)
        self.stops = set(until or ()) | {MAGIC}
        self.stopped_at = None
        self.error = None
        self.insns = 0
        for a in self.hooks:                  # faked binary functions return at once ('bx lr' trap)
            if self.r32(a) != BX_LR:
                self.w32(a, BX_LR)
        pc = addr
        while True:
            self.redirect = None
            try:
                uc.emu_start(pc, MAGIC + 0x1ff0)
            except UcError as e:
                if self.error is None:
                    self.error = 'unicorn: %s at pc=%#x' % (e, uc.reg_read(UC_ARM_REG_PC))
            if self.error or self.stopped_at is not None or self.redirect is None:
                break
            pc = self.redirect
        if self.error:
            raise Stop(self.error)
        return self.stopped_at

    def _on_bad_mem(self, uc, access, address, size, value, user):
        self.error = 'invalid memory access %#x (pc=%#x)' % (address, uc.reg_read(UC_ARM_REG_PC))
        return False

    def _ret(self, r0=None):
        uc = self.uc
        if r0 is not None:
            uc.reg_write(UC_ARM_REG_R0, r0 & 0xffffffff)
        # the hooked address holds a 'bx lr' trap (see install_traps): it returns to the caller

    def _on_code(self, uc, address, size, user):
        if self.redirect is not None or self.error is not None or self.stopped_at is not None:
            return          # a stop is pending; unicorn may still report the rest of the block
        self.insns += 1
        if self.insns > self.max_insns:
            self.error = 'instruction limit at %#x' % address
            uc.emu_stop()
            return
        if address in self.stops:
            self.stopped_at = address
            uc.emu_stop()
            return
        if address == CB_ADDR:
            st = uc.reg_read(UC_ARM_REG_R0)
            self.calls.append(('ui_callback', st))
            self._ret()
            return
        if address in self.hooks:
            try:
                self.hooks[address](self)
            except Stop as e:
                self.error = str(e)
                uc.emu_stop()
            return
        if self.plt_lo <= address < self.plt_hi:
            name = self.plt.get(address)
            if name is None:
                self.error = 'jump into middle of PLT %#x' % address
                uc.emu_stop()
                return
            try:
                self._plt(name)
            except Stop as e:
                self.error = str(e)
                uc.emu_stop()
            return

    # ---- libc / libstdc++ ----
    def _varargs(self, start_reg_index):
        """iterator over 32-bit vararg words following AAPCS (core regs then stack)"""
        uc = self.uc
        regs = [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(4)]
        sp = uc.reg_read(UC_ARM_REG_SP)
        state = {'i': start_reg_index, 'sp': sp}

        def word():
            if state['i'] < 4:
                v = regs[state['i']]
                state['i'] += 1
                return v
            v = self.r32(state['sp'])
            state['sp'] += 4
            return v

        def dbl():
            if state['i'] < 4 and state['i'] % 2:
                state['i'] += 1
            if state['i'] >= 4:
                state['i'] = 4
                if state['sp'] % 8:
                    state['sp'] += 4
            lo = word()
            hi = word()
            return struct.unpack('<d', struct.pack('<II', lo, hi))[0]
        return word, dbl

    def _format(self, fmt, word, dbl):
        out = ''
        i = 0
        while i < len(fmt):
            c = fmt[i]
            if c != '%':
                out += c
                i += 1
                continue
            m = re.match(r'%([-+ 0#]*)(\d*)(?:\.(\d+))?(l{0,2}|z)?([dixXusfgcp%])', fmt[i:])
            if not m:
                raise Stop('printf format %r' % fmt[i:])
            flags, width, prec, ln, conv = m.groups()
            spec = '%' + flags + width + ('.' + prec if prec else '')
            if conv == '%':
                out += '%'
            elif conv in 'di':
                v = word()
                v = v - (1 << 32) if v & 0x80000000 else v
                out += (spec + 'd') % v
            elif conv in 'uxX':
                out += (spec + conv) % word()
            elif conv == 's':
                out += (spec + 's') % self.cstr(word())
            elif conv == 'c':
                out += chr(word() & 0xff)
            elif conv in 'fg':
                out += (spec + conv) % dbl()
            elif conv == 'p':
                out += hex(word())
            i += len(m.group(0))
        return out

    def _plt(self, name):
        uc = self.uc
        R = lambda i: uc.reg_read(UC_ARM_REG_R0 + i)
        if name == 'printf':
            word, dbl = self._varargs(1)
            s = self._format(self.cstr(R(0)), word, dbl)
            self.log.append(s)
            return self._ret(len(s))
        if name == 'puts':
            self.log.append(self.cstr(R(0)) + '\n')
            return self._ret(1)
        if name == 'strlen':
            return self._ret(len(self.cstr(R(0), 1 << 20)))
        if name in ('memcpy', 'memmove'):
            if R(2):
                self.wbytes(R(0), self.rbytes(R(1), R(2)))
            return self._ret(R(0))
        if name == 'memset':
            self.wbytes(R(0), bytes([R(1) & 0xff]) * R(2))
            return self._ret(R(0))
        if name in ('_Znwj', 'malloc', '_Znaj'):
            return self._ret(self.malloc(R(0)))
        if name in ('_ZdlPv', '_ZdlPvj', 'free', '_ZdaPv'):
            p = R(0)
            if p and not (HEAP <= p < HEAP + HEAP_SIZE):
                raise Stop('delete of non-heap pointer %#x (pc lr=%#x)' % (p, uc.reg_read(UC_ARM_REG_LR)))
            self.calls.append(('delete', p))
            return self._ret()
        if name == 'floor':
            d0 = struct.unpack('<d', struct.pack('<Q', uc.reg_read(UC_ARM_REG_D0)))[0]
            uc.reg_write(UC_ARM_REG_D0, struct.unpack('<Q', struct.pack('<d', math.floor(d0)))[0])
            return self._ret()
        if name == 'sqrt':
            d0 = struct.unpack('<d', struct.pack('<Q', uc.reg_read(UC_ARM_REG_D0)))[0]
            uc.reg_write(UC_ARM_REG_D0, struct.unpack('<Q', struct.pack('<d', math.sqrt(d0)))[0])
            return self._ret()
        if name == '_ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE9_M_createERjj':
            cap = self.r32(R(1))
            p = self.malloc(cap + 1)
            return self._ret(p)
        if name == '_ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE9_M_assignERKS4_':
            d, src = R(0), R(1)
            if d != src:
                txt = self.read_string(src).encode('latin-1')
                cap = 15 if self.r32(d) == d + 8 else self.r32(d + 8)
                if len(txt) > cap:
                    p = self.malloc(len(txt) + 1)
                    self.w32(d, p)
                    self.w32(d + 8, len(txt))
                self.wbytes(self.r32(d), txt + b'\0')
                self.w32(d + 4, len(txt))
            return self._ret(d)
        if name == 'memcmp':
            a, b = self.rbytes(R(0), R(2)), self.rbytes(R(1), R(2))
            return self._ret(0 if a == b else (1 if a > b else -1))
        if name == '_ZNKSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE7compareEPKc':
            a = self.read_string(R(0))
            b = self.cstr(R(1))
            return self._ret(0 if a == b else (1 if a > b else -1))
        if name.startswith('_ZSt16__ostream_insert') or name in ('_ZNSo5flushEv', '_ZNSo3putEc') \
                or name.startswith('_ZNSo9_M_insert') or name.startswith('_ZNSolsE'):
            self.calls.append(('cout', name))
            return self._ret(R(0))
        raise Stop('unimplemented PLT call %s (lr=%#x)' % (name, uc.reg_read(UC_ARM_REG_LR)))
