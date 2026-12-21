# Design

All addresses are virtual addresses in OpenCentauri v0.3.0 `/app/app`
(sha256 `515d4d42e811981578e7fa2755efef149498d228ff380c285ee1e83fda7ca907`; stripped,
non-PIE ARM32 hard-float ELF). In the code segment, file offset = address − 0x10000.

## Why a binary patch

The application is Elegoo's C++ port of Klipper. Elegoo's published
source is newer than the 1.1.40 build that OpenCentauri 0.3.0 is based on, so
rebuilding from source would not give the same program. The patch therefore keeps the
original binary and adds a small amount of new code, which is easy to review: see
`out/change_report.txt` after `make_all.sh` (every changed byte with disassembly).

## Hooks

| Hook | Site | Original | Purpose |
| --- | --- | --- | --- |
| H1 | 0x1051f8 | `push {r4-r11,lr}` (entry of `cmd_BED_MESH_CALIBRATE`) | Parse and validate `ADAPTIVE`, `MESH_MIN`, `MESH_MAX`, `PROBE_COUNT`; store the request; stop on invalid input before anything moves |
| H2a | 0x1050dc | `cmp r6, #0` (in `update_config`) | Force the "configuration changed" path when an adaptive request is pending |
| H2b | 0x104fac | `bl _verify_algorithm` | After the original reset to config values, write the adaptive area, N × N, lagrange, `mesh_pps 6,6`; clear stored fast-mesh corner values |
| H3 | 0x104578 | `ldr r3, [fp, #196]` (before `save_profile` in `probe_finalize`) | Skip saving the adaptive mesh to a profile (RAM only) |
| H4x | 0x104464 | `movw r1, #0xe80` (after the X table-size error message) | In adaptive mode, stop instead of continuing with a wrong table |
| H4y | 0x104638 | `ldr r1, [sp, #132]` (after the Y table-size message) | Same for Y (the original only logs this case) |

Every path that probes a bed mesh (including auto-leveling from the screen) goes
through `cmd_BED_MESH_CALIBRATE`, and H1 clears the request flag on every call, so a
stale request cannot leak into a later normal mesh.

## Code and data placement

- Cave A 0x391fa0–0x392590 (1520 bytes) and cave B 0x392750–0x392de0 (1680 bytes):
  zero-filled areas inside the read-only, executable segment. OpenCentauri's own patch
  code sits next to them (0x391ec0–0x391f98 and 0x3925a0–0x392744) and is untouched.
- State (flag, N, requested min/max; 40 bytes) at 0x42ce90, right after the original
  `.bss`. The second `PT_LOAD` header's `p_memsz` grows from 0x4ae8c to 0x4aec0; the
  end stays on the same 4 KiB page, so the initial program break (0x42d000) does not
  change.
- `src/adaptive.c` is compiled with clang as freestanding Thumb code (`-Oz`,
  `vfpv3-d16`, hard-float, no libc, no writable data). It calls only existing firmware
  functions by absolute address: `GCodeCommand::get_string`, the std::string
  constructor, `operator delete`, `Printer::GetInstance`, `Printer::invoke_shutdown`,
  the UI probe-state callbacks and the firmware logger. `src/stubs.S` holds the ARM
  entry stubs that preserve the original instructions and registers.

## Behaviour details

- `ADAPTIVE` absent or `0`: nothing changes. Any other value than `0`/`1` stops.
- `MESH_MIN`, `MESH_MAX`: `x,y` with plain decimal numbers (no exponent, NaN or inf).
  `min >= max` on either axis stops. Values outside the configured
  `[bed_mesh] mesh_min/mesh_max` are clamped to them.
- `PROBE_COUNT`: `n` or `n,m`; N = max, clamped to 3–6.
- If the area is narrower than (N − 1) × 5 mm on an axis, it is widened around its
  centre (staying inside the limits).
- Round beds (`mesh_radius`) are rejected; the CC1 bed is rectangular.
- Errors: `Printer::invoke_shutdown` plus the UI probe-state callback with state 2, the
  same sequence the firmware uses when probing fails. The screen shows ErrorCode 502.
- Logging uses the firmware's own logger with tag `bed_mesh`; every line contains
  `ADAPTIVE`. On the printer the lines end up in `/board-resource/log*`.

## Verification

- `test/test_adaptive.py` (350 checks) runs the real code of the patched binary in the
  Unicorn emulator: the hooks, the real `update_config`, `_verify_algorithm` and
  `_generate_points`, and the whole `cmd_BED_MESH_CALIBRATE` with probing faked. Calls
  into shared libraries and a few firmware functions are emulated in Python. With the
  flag off, results are compared against the original binary.
- The patcher checks the ELF and program headers, each hook's original instruction and
  that both caves are still zero before writing.
- A load test under qemu-arm-static in the OC 0.3.0 root filesystem gave the same file
  accesses and the same initial program break for the original and the patched binary.
- On a real CC1 (OC 0.3.0): a print with `ADAPTIVE=1` probed a 4 × 4 grid over the
  print area only and printed normally; prints without `ADAPTIVE` behave as before.

## Known limits

- The mesh is probed with the printer's current Z reference. If homing and probing
  happen at different temperatures than your usual mesh, the first layer can shift by a
  constant amount; tune Z-offset once if needed.
- Outside the probed area the correction comes from the mesh edge (Klipper clamps to
  the nearest edge; assumed to be the same here, not separately verified), so a purge
  line far from the print gets the edge correction. At a typical purge height this is
  rarely visible.
- Only OpenCentauri 0.3.0 is supported. Other versions have different addresses and
  the patcher refuses them.
