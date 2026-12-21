#!/usr/bin/env python3
"""Emulator tests for the adaptive bed mesh patch. Runs real code of the patched /app/app."""
import math, os, struct, sys
from unicorn.arm_const import *
from emu import Emu, Stop, HEAP, STACK, STACK_SIZE, MAGIC, CB_ADDR, CB_TABLE, STATE

HERE = os.path.dirname(os.path.abspath(__file__))
# usage: python3 test_adaptive.py [patched app] [original OC 0.3.0 app]
APP = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'out', 'app_adaptive')
ORIG = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, '..', 'out', 'app.orig')

A_CMD = 0x1051f8
A_UPDATE_CONFIG = 0x104bbc
A_GET_STRING = 0x44940
A_PRINTER_INST = 0x4b730
A_INVOKE_SHUTDOWN = 0x55184
A_GET_CMD_PARAMS = 0x462a0
A_UPDATE_PROBE_POINTS = 0x1b7198

failures = []
passes = 0


def check(cond, what):
    global passes
    if cond:
        passes += 1
        print('  ok:', what)
    else:
        failures.append(what)
        print('  FAIL:', what)


class Env:
    """One emulator instance with fake GCodeCommand objects and a BedMeshCalibrate object."""

    def __init__(self, app=APP):
        e = self.e = Emu(app)
        self.params = {}            # gcmd address -> dict
        self.shutdowns = 0
        self.printer = e.malloc(600)
        e.wbytes(self.printer, bytes(600))
        e.hooks[A_GET_STRING] = self._get_string
        e.hooks[A_PRINTER_INST] = lambda emu: emu._ret(self.printer)
        e.hooks[A_INVOKE_SHUTDOWN] = self._shutdown
        e.hooks[A_GET_CMD_PARAMS] = lambda emu: emu._ret()
        e.hooks[A_UPDATE_PROBE_POINTS] = self._update_probe_points
        e.hooks[0xf87b0] = lambda emu: emu._ret()   # std::endl on std::cout (not constructed here)
        e.hooks[0x26b9c8] = self._log
        e.w32(CB_TABLE + 4 * 5, CB_ADDR)      # one registered UI callback (slot 5)
        self.probe_points = None

    # --- fakes for binary functions ---
    def _get_string(self, e):
        ret, gcmd, name_p, def_p = (e.reg(UC_ARM_REG_R0 + i) for i in range(4))
        name = e.read_string(name_p)
        params = self.params[gcmd]
        if name in params:
            e.make_string(ret, params[name])
        else:  # move from the default argument, like the real get_string
            dp = e.r32(def_p)
            if dp == def_p + 8:
                e.make_string(ret, e.read_string(def_p))
            else:
                e.w32(ret, dp)
                e.w32(ret + 4, e.r32(def_p + 4))
                e.w32(ret + 8, e.r32(def_p + 8))
                e.w32(def_p, def_p + 8)
                e.w32(def_p + 4, 0)
                e.wbytes(def_p + 8, b'\0')
        e.calls.append(('get_string', name))
        e._ret(ret)

    def _log(self, e):
        # firmware logger: (tag, level, file, line, fmt, ...) - fmt on the stack, varargs after it
        tag, level = e.cstr(e.reg(UC_ARM_REG_R0)), e.reg(UC_ARM_REG_R1)
        sp = e.reg(UC_ARM_REG_SP)
        fmt = e.cstr(e.r32(sp))
        st = {'sp': sp + 4}

        def word():
            v = e.r32(st['sp']); st['sp'] += 4; return v

        def dbl():
            if st['sp'] % 8:
                st['sp'] += 4
            v = e.rdbl(st['sp']); st['sp'] += 8; return v
        msg = e._format(fmt, word, dbl)
        e.log.append('[%s][%s] %s' % (tag, {2: 'Error', 4: 'Info'}.get(level, level), msg))
        e._ret()

    def _shutdown(self, e):
        if e.reg(UC_ARM_REG_R0) != self.printer:
            raise Stop('invoke_shutdown with wrong this')
        s = e.reg(UC_ARM_REG_R1)
        if e.r32(s) != s + 8 or e.r32(s + 4) != 0:
            raise Stop('invoke_shutdown with a bad string argument')
        self.shutdowns += 1
        e._ret()

    def _update_probe_points(self, e):
        v = e.reg(UC_ARM_REG_R1)
        b, en = e.r32(v), e.r32(v + 4)
        pts = []
        for p in range(b, en, 12):
            pts.append(tuple(e.read_vec_doubles(p)))
        self.probe_points = pts
        e._ret()

    def gcmd(self, params):
        a = self.e.malloc(16)
        self.params[a] = params
        return a

    # --- BedMeshCalibrate object as after startup with the stock printer.cfg ---
    def make_bmc(self, lim_min=(20.0, 20.0), lim_max=(246.0, 246.0), radius=0.0, algo='bicubic'):
        e = self.e
        o = e.malloc(400)
        e.wbytes(o, bytes(400))
        e.wdbl(o + 16, radius)
        e.make_vec_doubles(o + 24, [])
        e.w32(o + 36, 0)
        e.w32(o + 40, 11); e.w32(o + 44, 11)
        e.make_vec_doubles(o + 48, list(lim_min))
        e.make_vec_doubles(o + 60, list(lim_max))
        e.w32(o + 72, 3); e.w32(o + 76, 3)
        e.make_string(o + 80, algo)
        e.wdbl(o + 104, 0.2)
        e.wdbl(o + 112, radius)
        e.make_vec_doubles(o + 120, [])
        # m_orig_points: the 11x11 grid generated at startup
        pts = expected_points(lim_min, lim_max, 11)
        arr = e.malloc(12 * len(pts))
        for i, pt in enumerate(pts):
            e.make_vec_doubles(arr + 12 * i, list(pt))
        e.w32(o + 200, arr); e.w32(o + 204, arr + 12 * len(pts)); e.w32(o + 208, arr + 12 * len(pts))
        e.make_vec_doubles(o + 132, list(lim_min))
        e.make_vec_doubles(o + 144, list(lim_max))
        e.w32(o + 156, 0)
        # m_substituted_indices: empty std::map (header at +176)
        e.w32(o + 176, 0); e.w32(o + 180, 0); e.w32(o + 184, o + 176); e.w32(o + 188, o + 176); e.w32(o + 192, 0)
        self.bedmesh = e.malloc(256)
        e.wbytes(self.bedmesh, bytes(256))
        e.w32(o + 196, self.bedmesh)
        helper = e.malloc(128)
        e.wbytes(helper, bytes(128))
        e.make_vec_doubles(helper + 56, [])
        e.make_vec_doubles(helper + 68, [0.1, 0.2, 0.3, 0.4])
        e.w32(o + 224, helper)
        self.helper = helper
        e.wdbl(o + 256, radius)
        e.make_vec_doubles(o + 264, [])
        e.make_vec_doubles(o + 280, list(lim_min))
        e.make_vec_doubles(o + 292, list(lim_max))
        e.w32(o + 304, 11); e.w32(o + 308, 11)
        e.w32(o + 312, 3); e.w32(o + 316, 3)
        e.make_string(o + 320, algo)
        e.wdbl(o + 344, 0.2)
        return o

    def state(self):
        e = self.e
        return dict(flag=e.r32(STATE), n=e.r32(STATE + 4),
                    req_min=(e.rdbl(STATE + 8), e.rdbl(STATE + 16)),
                    req_max=(e.rdbl(STATE + 24), e.rdbl(STATE + 32)))

    def set_state(self, flag, n=4, rmin=(0, 0), rmax=(0, 0)):
        e = self.e
        e.w32(STATE, flag); e.w32(STATE + 4, n)
        e.wdbl(STATE + 8, rmin[0]); e.wdbl(STATE + 16, rmin[1])
        e.wdbl(STATE + 24, rmax[0]); e.wdbl(STATE + 32, rmax[1])


CALLEE = {UC_ARM_REG_R4: 0x44444444, UC_ARM_REG_R5: 0x55555555, UC_ARM_REG_R6: 0x66666666,
          UC_ARM_REG_R7: 0x77777777, UC_ARM_REG_R8: 0x88888888, UC_ARM_REG_R9: 0x99999999,
          UC_ARM_REG_R10: 0xaaaaaaaa, UC_ARM_REG_R11: 0xbbbbbbbb}


def set_dregs(e):
    for i in range(8, 16):
        e.uc.reg_write(UC_ARM_REG_D0 + i, 0x4000000000000000 + i)


def dregs_ok(e):
    return all(e.uc.reg_read(UC_ARM_REG_D0 + i) == 0x4000000000000000 + i for i in range(8, 16))


# ---------------------------------------------------------------- H1
def run_h1(params, bmc_kwargs=None):
    env = Env()
    e = env.e
    o = env.make_bmc(**(bmc_kwargs or {}))
    g = env.gcmd(params)
    env.set_state(0x5a5a5a5a)  # garbage from an earlier run must be reset
    set_dregs(e)
    sp0 = STACK + STACK_SIZE - 0x1000
    stop = e.call(A_CMD, args=(o, g), sp=sp0, regs=CALLEE, until={0x1051fc})
    res = dict(env=env, o=o, g=g, stop=stop, sp=e.reg(UC_ARM_REG_SP), sp0=sp0,
               st=env.state(), log=''.join(e.log), cbs=[c for c in e.calls if c[0] == 'ui_callback'])
    regs_ok = all(e.reg(r) == v for r, v in CALLEE.items()) and dregs_ok(e)
    if stop == 0x1051fc:
        # original prologue (push {r4-r11, lr}) must have run with the original registers
        saved = [e.r32(sp0 - 36 + 4 * i) for i in range(9)]
        res['continued_ok'] = (res['sp'] == sp0 - 36 and saved[:8] == list(CALLEE.values())
                               and saved[8] == MAGIC and e.reg(UC_ARM_REG_R0) == o
                               and e.reg(UC_ARM_REG_R1) == g and e.reg(UC_ARM_REG_LR) == MAGIC and regs_ok)
    else:
        res['returned_ok'] = (stop == MAGIC and res['sp'] == sp0 and regs_ok)
    return res


def t_h1():
    print('H1: parameters of BED_MESH_CALIBRATE')
    ok_cases = [
        ({}, None),
        ({'METHOD': 'fast'}, None),
        ({'ADAPTIVE': '0', 'MESH_MIN': 'x'}, None),
        ({'ADAPTIVE': '1', 'MESH_MIN': '72.5,80.1', 'MESH_MAX': '150,160.25', 'PROBE_COUNT': '4,4'},
         (4, (72.5, 80.1), (150, 160.25))),
        ({'ADAPTIVE': '1', 'METHOD': 'fast', 'MESH_MIN': '-5.5,-3', 'MESH_MAX': '+300.125,.5', 'PROBE_COUNT': '3,7'},
         (6, (-5.5, -3), (300.125, 0.5))),
        ({'ADAPTIVE': '1', 'MESH_MIN': '10,20', 'MESH_MAX': '30,40', 'PROBE_COUNT': '2'}, (3, (10, 20), (30, 40))),
        ({'ADAPTIVE': '1', 'MESH_MIN': '10,20', 'MESH_MAX': '30,40', 'PROBE_COUNT': '5'}, (5, (10, 20), (30, 40))),
        ({'ADAPTIVE': '1', 'MESH_MIN': '10,20', 'MESH_MAX': '30,40', 'PROBE_COUNT': '8,8'}, (6, (10, 20), (30, 40))),
        ({'ADAPTIVE': '1', 'MESH_MIN': '10,20', 'MESH_MAX': '30,40', 'PROBE_COUNT': '0,0'}, (3, (10, 20), (30, 40))),
        ({'ADAPTIVE': '1', 'MESH_MIN': '0.123456789123,1.', 'MESH_MAX': '999999,2', 'PROBE_COUNT': '4,5'},
         (5, (0.123456789, 1.0), (999999, 2))),
    ]
    for params, exp in ok_cases:
        r = run_h1(params)
        name = 'H1 %r' % params
        check(r['stop'] == 0x1051fc and r['continued_ok'], name + ': continues into the original command')
        check(r['env'].shutdowns == 0 and not r['cbs'], name + ': no stop')
        if exp is None:
            check(r['st']['flag'] == 0, name + ': flag cleared')
        else:
            n, mn, mx = exp
            st = r['st']
            check(st['flag'] == 1 and st['n'] == n, name + ': flag=1, n=%d (got %r)' % (n, st))
            check(all(abs(a - b) < 1e-9 for a, b in zip(st['req_min'] + st['req_max'], mn + mx)),
                  name + ': values %r' % (st,))
            check('ADAPTIVE=1 requested' in r['log'], name + ': log line')

    base = {'ADAPTIVE': '1', 'MESH_MIN': '10,20', 'MESH_MAX': '30,40', 'PROBE_COUNT': '4,4'}
    bad = [
        dict(base, ADAPTIVE='yes'), dict(base, ADAPTIVE='2'), dict(base, ADAPTIVE=''),
        {k: v for k, v in base.items() if k != 'MESH_MIN'},
        {k: v for k, v in base.items() if k != 'MESH_MAX'},
        {k: v for k, v in base.items() if k != 'PROBE_COUNT'},
        dict(base, MESH_MIN='nan,20'), dict(base, MESH_MIN='inf,20'), dict(base, MESH_MAX='30,-inf'),
        dict(base, MESH_MIN='1e3,20'), dict(base, MESH_MIN='10,'), dict(base, MESH_MIN=',20'),
        dict(base, MESH_MIN='10;20'), dict(base, MESH_MIN='10,20,30'), dict(base, MESH_MIN='abc'),
        dict(base, MESH_MIN='10 ,20'), dict(base, MESH_MIN='1234567,20'), dict(base, MESH_MIN='.,20'),
        dict(base, MESH_MIN='-,20'), dict(base, MESH_MIN=''), dict(base, MESH_MIN='{adaptive_bed_mesh_min[0]},20'),
        dict(base, MESH_MIN='30,20'), dict(base, MESH_MIN='31,20'), dict(base, MESH_MIN='10,40'),
        dict(base, PROBE_COUNT='4.0'), dict(base, PROBE_COUNT=''), dict(base, PROBE_COUNT='a'),
        dict(base, PROBE_COUNT='4,'), dict(base, PROBE_COUNT='4,4,4'), dict(base, PROBE_COUNT='100'),
        dict(base, PROBE_COUNT='-4'),
        dict(base, MESH_MIN='1' * 70 + ',2'),
    ]
    for params in bad:
        r = run_h1(params)
        name = 'H1 bad %r' % {k: v[:20] for k, v in params.items()}
        check(r['stop'] == MAGIC and r.get('returned_ok'), name + ': command aborted, registers restored')
        check(r['env'].shutdowns == 1 and r['cbs'] == [('ui_callback', 2)], name + ': shutdown + UI error')
        check(r['st']['flag'] == 0, name + ': flag 0')
        check('[bed_mesh][Error] ADAPTIVE error' in r['log'], name + ': error logged')
    # printer config problems
    for kw, why in (({'radius': 100.0}, 'round bed'), ({'lim_min': (20, 20), 'lim_max': (20, 246)}, 'limits'),
                    ({'lim_min': (20, 20), 'lim_max': (30, 246)}, 'bed smaller than 3 pts * 5mm')):
        r = run_h1(dict(base, PROBE_COUNT='6'), kw)
        check(r['stop'] == MAGIC and r['env'].shutdowns == 1 and r['st']['flag'] == 0, 'H1 %s: aborted' % why)
    r = run_h1(base)
    print('  sample log:', r['log'].strip())


# ---------------------------------------------------------------- H2a
def t_h2a():
    print('H2a: update_config decision')
    for r6 in (0, 1):
        for flag in (0, 1):
            env = Env()
            e = env.e
            env.set_state(flag)
            regs = dict(CALLEE)
            regs[UC_ARM_REG_R6] = r6
            regs[UC_ARM_REG_R0] = 0x1000
            regs[UC_ARM_REG_R1] = 0x1001
            stop = e.call(0x1050dc, regs=regs, until={0x104fa8, 0x1050e4})
            exp = 0x104fa8 if (r6 or flag) else 0x1050e4
            same = all(e.reg(r) == v for r, v in regs.items())
            check(stop == exp and same, 'H2a r6=%d flag=%d -> %#x (got %s)' % (r6, flag, exp, stop and hex(stop)))


# ---------------------------------------------------------------- H2b via the real update_config
def expected_points(amin, amax, n):
    """BedMeshCalibrate::_generate_points (rectangular bed)"""
    xd = math.floor((amax[0] - amin[0]) / (n - 1) * 100) / 100
    yd = math.floor((amax[1] - amin[1]) / (n - 1) * 100) / 100
    maxx = amin[0] + xd * (n - 1)
    pts, y = [], amin[1]
    for i in range(n):
        for j in range(n):
            x = amin[0] + j * xd if i % 2 == 0 else maxx - j * xd
            pts.append((x, y))
        y += yd
    return pts


def run_update_config(flag, n=4, rmin=(0, 0), rmax=(0, 0), app=APP, **bmc):
    env = Env(app)
    e = env.e
    o = env.make_bmc(**bmc)
    g = env.gcmd({})
    env.set_state(flag, n, rmin, rmax)
    set_dregs(e)
    stop = e.call(A_UPDATE_CONFIG, args=(o, g), regs=CALLEE)
    regs_ok = all(e.reg(r) == v for r, v in CALLEE.items()) and dregs_ok(e)
    return env, o, stop, regs_ok


def t_h2b():
    print('H2b: real update_config + _generate_points')
    # unpatched behaviour reference: the original binary, same object
    env0, o0, stop0, ok0 = run_update_config(0, app=ORIG)
    ref_pts = env0.probe_points
    check(stop0 == MAGIC and ok0 and len(ref_pts) == 121, 'original app: stored 11x11 points (%d)' % len(ref_pts))
    env, o, stop, ok = run_update_config(0)
    check(stop == MAGIC and ok and env.probe_points == ref_pts, 'flag 0: identical to the original app')
    e = env.e
    check(e.read_string(o + 320) == 'bicubic' and e.r32(o + 304) == 11 and e.r32(o + 312) == 3,
          'flag 0: config untouched')
    check(e.read_vec_doubles(env.helper + 68) == [0.1, 0.2, 0.3, 0.4], 'flag 0: fast corner data kept')

    cases = [
        # requested min, max, n, expected area min, max
        ((72.5, 80.1), (150, 160.25), 4, (72.5, 80.1), (150, 160.25), ''),
        ((-5, -3), (300, 100), 6, (20, 20), (246, 100), 'clamped'),
        ((0, 0), (10, 10), 4, (20, 20), (35, 35), 'clamped'),           # fully outside -> nearest corner
        ((250, 250), (260, 300), 4, (231, 231), (246, 246), 'clamped'),
        ((100, 100), (105, 104), 4, (95, 94.5), (110, 109.5), 'widened'),  # 5x4 mm object, 4x4 -> 15 mm
        ((100, 100), (101, 101), 6, (88, 88), (113, 113), 'widened'),
        ((20, 120), (246, 130), 5, (20, 115), (246, 135), 'widened'),     # long, narrow
        ((20, 20), (246, 246), 6, (20, 20), (246, 246), ''),
        ((20, 20), (246, 246), 3, (20, 20), (246, 246), ''),
        ((240, 21), (246, 30), 4, (231, 20), (246, 35), "widened"),   # widened at the edge
    ]
    for rmin, rmax, n, amin, amax, note in cases:
        env, o, stop, ok = run_update_config(1, n, rmin, rmax)
        e = env.e
        name = 'H2b %r..%r n=%d' % (rmin, rmax, n)
        check(stop == MAGIC and ok, name + ': update_config returns, registers preserved')
        got_min, got_max = e.read_vec_doubles(o + 132), e.read_vec_doubles(o + 144)
        check(all(abs(a - b) < 1e-9 for a, b in zip(got_min + got_max, list(amin) + list(amax))),
              name + ': area %r %r (got %r %r)' % (amin, amax, got_min, got_max))
        check(e.read_vec_doubles(o + 280) == got_min and e.read_vec_doubles(o + 292) == got_max,
              name + ': m_mesh_config.mesh_min/max too')
        check(e.r32(o + 304) == n and e.r32(o + 308) == n and e.r32(o + 312) == 6 and e.r32(o + 316) == 6,
              name + ': counts and pps')
        check(e.read_string(o + 320) == 'lagrange', name + ': algorithm lagrange')
        check(e.r32(o + 156) == 0 and e.r32(o + 276) == 0, name + ': rri 0')
        check(e.read_vec_doubles(env.helper + 68) == [], name + ': fast corner data cleared')
        check(e.read_vec_doubles(o + 48) == [20, 20] and e.read_vec_doubles(o + 60) == [246, 246]
              and e.r32(o + 40) == 11 and e.read_string(o + 80) == 'bicubic', name + ': printer config untouched')
        pts = env.probe_points or []
        exp = expected_points(amin, amax, n)
        check(len(pts) == n * n and all(abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6 for a, b in zip(pts, exp)),
              name + ': %d probe points as expected' % (n * n))
        check(all(20 - 1e-9 <= x <= 246 + 1e-9 and 20 - 1e-9 <= y <= 246 + 1e-9 for x, y in pts),
              name + ': all points inside the printer limits')
        log = ''.join(e.log)
        check('ADAPTIVE mesh %dx%d' % (n, n) in log and (note in log), name + ': log %r' % note)
        check(env.shutdowns == 0, name + ': no stop')
    print('  sample log:', [l for l in env.e.log if 'ADAPTIVE' in l][0].strip())

    # long algorithm string on the heap (e.g. after ALGORITHM=...): written in place
    env = Env()
    e = env.e
    o = env.make_bmc(algo='bicubic_with_a_very_long_name')
    env.set_state(1, 4, (50, 50), (100, 100))
    stop = e.call(A_UPDATE_CONFIG, args=(o, env.gcmd({})))
    check(stop == MAGIC and e.read_string(o + 320) == 'lagrange' and e.r32(o + 320) != o + 328,
          'H2b heap algorithm string written in place')


# ---------------------------------------------------------------- H3
def t_h3():
    print('H3: probe_finalize save_profile')
    for flag in (0, 1):
        env = Env()
        e = env.e
        o = env.make_bmc()
        env.set_state(flag)
        regs = dict(CALLEE)
        regs[UC_ARM_REG_R11] = o
        regs[UC_ARM_REG_R0] = 1; regs[UC_ARM_REG_R1] = 2; regs[UC_ARM_REG_R2] = 3; regs[UC_ARM_REG_R12] = 4
        set_dregs(e)
        stop = e.call(0x104578, regs=regs, until={0x10457c, 0x1045c4})
        same = all(e.reg(r) == v for r, v in CALLEE.items() if r != UC_ARM_REG_R11) and e.reg(UC_ARM_REG_R11) == o
        if flag:
            check(stop == 0x1045c4 and env.state()['flag'] == 0 and same and dregs_ok(e),
                  'H3 flag 1: save_profile skipped, flag cleared')
            check('[bed_mesh][Info] ADAPTIVE mesh active (RAM only, profile not saved)' in ''.join(e.log), 'H3 flag 1: logged')
        else:
            check(stop == 0x10457c and e.reg(UC_ARM_REG_R3) == env.bedmesh and same and
                  e.reg(UC_ARM_REG_R0) == 1 and e.reg(UC_ARM_REG_R1) == 2 and e.reg(UC_ARM_REG_R2) == 3,
                  'H3 flag 0: original instruction executed, continues to save_profile')


# ---------------------------------------------------------------- H4x / H4y
def t_h4():
    print('H4x/H4y: probe_finalize table size checks')
    for flag in (0, 1):
        env = Env()
        e = env.e
        env.set_state(flag)
        sp0 = STACK + STACK_SIZE - 0x2000
        regs = dict(CALLEE); regs[UC_ARM_REG_R0] = 7; regs[UC_ARM_REG_R2] = 9; regs[UC_ARM_REG_R3] = 10
        stop = e.call(0x104464, sp=sp0, regs=regs, until={0x104468})
        same = all(e.reg(r) == v for r, v in CALLEE.items())
        check(stop == 0x104468 and e.reg(UC_ARM_REG_R1) == 0xe80 and same and e.reg(UC_ARM_REG_SP) == sp0
              and e.reg(UC_ARM_REG_R0) == 7, 'H4x flag %d: continues to the original return path' % flag)
        check(env.shutdowns == flag and env.state()['flag'] == 0, 'H4x flag %d: stop=%d' % (flag, flag))

        env = Env()
        e = env.e
        env.set_state(flag)
        e.w32(sp0 + 132, 0x12345678)
        e.w32(sp0 + 232, 0xdeadbeef)
        stop = e.call(0x104638, sp=sp0, regs=CALLEE, until={0x10463c, 0x104468})
        same = all(e.reg(r) == v for r, v in CALLEE.items()) and e.reg(UC_ARM_REG_SP) == sp0
        if flag:
            check(stop == 0x104468 and e.reg(UC_ARM_REG_R1) == 0xe80 and e.r32(sp0 + 232) == 0 and same,
                  'H4y flag 1: jumps to the x-axis error return, row slot emptied')
            check(env.shutdowns == 1 and env.state()['flag'] == 0 and
                  [c for c in e.calls if c[0] == 'ui_callback'] == [('ui_callback', 2)], 'H4y flag 1: stopped')
        else:
            check(stop == 0x10463c and e.reg(UC_ARM_REG_R1) == 0x12345678 and e.r32(sp0 + 232) == 0xdeadbeef
                  and same and env.shutdowns == 0, 'H4y flag 0: original instruction, continues')


# ---------------------------------------------------------------- whole command
def t_cmd():
    print('Whole BED_MESH_CALIBRATE (real cmd + update_config, probing faked)')
    cases = [
        ({'ADAPTIVE': '1', 'METHOD': 'fast', 'MESH_MIN': '60,70', 'MESH_MAX': '140,120', 'PROBE_COUNT': '4,4'},
         expected_points((60, 70), (140, 120), 4)),
        ({'METHOD': 'fast'}, 'orig'),
        ({}, 'orig'),
        ({'ADAPTIVE': '1', 'MESH_MIN': '60,70', 'MESH_MAX': '50,120', 'PROBE_COUNT': '4,4'}, None),
    ]
    for app in (APP, ORIG):
        for params, exp in cases:
            if app == ORIG and exp is not None and exp != 'orig':
                exp = 'orig'          # unpatched firmware ignores ADAPTIVE and the area
            if app == ORIG and exp is None:
                exp = 'orig'
            env = Env(app)
            e = env.e
            o = env.make_bmc()
            g = env.gcmd(params)
            gio = e.malloc(64); e.w32(env.printer + 228, gio)
            al = e.malloc(128); e.w32(env.printer + 492, al)
            singles, probes = [], []
            e.hooks[0x4ac94] = lambda emu: (singles.append(emu.cstr(emu.reg(UC_ARM_REG_R1))), emu._ret())[1]
            e.hooks[0x1bb520] = lambda emu: (probes.append((emu.r32(env.helper + 68), emu.r32(env.helper + 72))), emu._ret())[1]
            stop = e.call(A_CMD, args=(o, g), regs=CALLEE)
            name = 'cmd %s %r' % ('patched' if app == APP else 'original', params)
            check(stop == MAGIC, name + ': returns')
            if exp is None:
                check(singles == [] and probes == [] and env.shutdowns == 1, name + ': aborted before SET_INDEX/probing')
                continue
            check(singles == ['BED_MESH_SET_INDEX INDEX=0'] and len(probes) == 1, name + ': SET_INDEX then start_probe (%r)' % singles)
            if 'METHOD' in params or exp != 'orig':
                check(probes and probes[0][0] == probes[0][1], name + ': no stored corner values at start_probe (fast not used)')
            pts = env.probe_points
            ref = expected_points((20, 20), (246, 246), 11) if exp == 'orig' else exp
            check(pts is not None and len(pts) == len(ref) and
                  all(abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6 for a, b in zip(pts, ref)),
                  name + ': probe points (%d)' % len(ref))
            check(env.state()['flag'] == (1 if (app == APP and exp != 'orig') else 0) or app == ORIG,
                  name + ': flag stays set until probe_finalize')


# ---------------------------------------------------------------- unchanged bytes
def t_diff():
    print('Changed bytes')
    a = open(ORIG, 'rb').read()
    b = open(APP, 'rb').read()
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    allowed = set()
    for va in (0x1051f8, 0x1050dc, 0x104fac, 0x104578, 0x104464, 0x104638):
        allowed |= set(range(va - 0x10000, va - 0x10000 + 4))
    allowed |= set(range(0x391fa0 - 0x10000, 0x392590 - 0x10000))
    allowed |= set(range(0x392750 - 0x10000, 0x392de0 - 0x10000))
    allowed |= set(range(200, 204))
    allowed |= set(range(0x176f10, 0x176f18))   # LED patch, if the input had it
    check(len(a) == len(b), 'same file size')
    check(all(i in allowed for i in diff), 'only hook sites, caves, MemSiz (and LED literal) differ')
    print('  %d bytes differ' % len(diff))


if __name__ == '__main__':
    for t in (t_diff, t_h1, t_h2a, t_h2b, t_h3, t_h4, t_cmd):
        try:
            t()
        except Stop as ex:
            failures.append('%s crashed: %s' % (t.__name__, ex))
            print('  CRASH:', ex)
    print('\n%d checks passed, %d failed' % (passes, len(failures)))
    sys.exit(1 if failures else 0)
