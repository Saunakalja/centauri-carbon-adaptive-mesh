# Adaptive bed mesh for Elegoo Centauri Carbon (OpenCentauri 0.3.0)

An unofficial binary patch for the printer application `/app/app` of
[OpenCentauri](https://github.com/OpenCentauri/cc-fw-tools) **v0.3.0** on the Elegoo
Centauri Carbon (CC1, firmware base 1.1.40). It adds an adaptive mode to
`BED_MESH_CALIBRATE`, so that the slicer can ask the printer to probe only the area
that the print uses, fresh before every print.

Not affiliated with Elegoo or the OpenCentauri project.

> **Status: experimental.** Tested on one CC1 running OC 0.3.0: with `ADAPTIVE=1` the
> printer probed only the print area (4 × 4 points over about 37 × 37 mm) and printed
> normally, and printing without `ADAPTIVE` works as before. The code is also tested in
> emulation (350 checks that run the real patched code). Use at your own risk and keep
> the backup described in [INSTALL.md](INSTALL.md). Reports from other printers are
> welcome.

## What it does

```
BED_MESH_CALIBRATE ADAPTIVE=1 MESH_MIN=x0,y0 MESH_MAX=x1,y1 PROBE_COUNT=nx,ny
```

- Probes a fresh mesh over the given rectangle only. Old Z values are never reused.
- The grid is always square: N × N points, N = max(nx, ny), limited to 3–6
  (OrcaSlicer always sends at least 4, so in practice 4 × 4 to 6 × 6). The
  rectangle itself can be any shape; X and Y spacing are independent.
- The area is clamped to the printer's `[bed_mesh] mesh_min` / `mesh_max`
  (20,20 – 246,246 on a stock CC1) and widened to at least 5 mm point spacing when the
  object is very small.
- Uses the same interpolation as the stock 6 × 6 mesh (lagrange, `mesh_pps 6,6`).
- The adaptive mesh lives in RAM only. It is not saved to any profile, so the stored
  default mesh and `printer.cfg` stay untouched.
- `METHOD=fast` is ignored when `ADAPTIVE=1` is given (an adaptive run always probes).
- Invalid or missing parameters stop the print **before** probing, the same way a
  probing error does. The screen shows ErrorCode 502 ("Leveling sensor data collection
  error"); the real reason is written to the log as `ADAPTIVE error: ...`.
- Without `ADAPTIVE`, or with `ADAPTIVE=0`, `BED_MESH_CALIBRATE` behaves exactly as in
  stock OC 0.3.0. An unpatched printer simply ignores the extra parameters and probes
  its normal mesh, so the same slicer start G-code works on both.

## Files

The [Releases](../../releases) page has ready-made files:

| File | Use when your current `/app/app` sha256 is | Result sha256 |
| --- | --- | --- |
| `app_adaptive` | `515d4d42…` (stock OC 0.3.0) | `cf0a5dfe254174f39acf58a42283abbb5863d0e5cd393164257e5ba252b60c40` |
| `app_adaptive_led` | `a11b2a3c…` (OC 0.3.0 + optional LED patch below) | `d8c821960ac226b133d75b364dfdb550cd4583bb20706b9fed6c3442277b9a50` |

Or make the file yourself from your own printer's `/app/app` with the standalone
patcher in this repository (Python 3, no dependencies). It checks every byte it
changes and writes nothing if anything does not match:

```
python3 adaptive_patch.py app app_adaptive
```

The result is byte-identical to the release file.

## Install

See [INSTALL.md](INSTALL.md) (English) or [docs/fi/ASENNUS.md](docs/fi/ASENNUS.md)
(Finnish). In short: back up, copy the new file over `/app/app` via ssh, reboot.
Reinstalling or updating the firmware removes the patch.

## Slicer setup (OrcaSlicer)

Replace the `BED_MESH_CALIBRATE` line in the machine start G-code with:

```
BED_MESH_CALIBRATE METHOD=fast ADAPTIVE=1 MESH_MIN={adaptive_bed_mesh_min[0]},{adaptive_bed_mesh_min[1]} MESH_MAX={adaptive_bed_mesh_max[0]},{adaptive_bed_mesh_max[1]} PROBE_COUNT={bed_mesh_probe_count[0]},{bed_mesh_probe_count[1]}
```

Printer settings → Basic information → Adaptive bed mesh:

| Setting | Value |
| --- | --- |
| Bed mesh min | 20,20 |
| Bed mesh max | 246,246 |
| Probe point distance | 50,50 |
| Mesh margin | 10 |

Each nozzle-size printer profile has its own start G-code and settings, so change
every profile you use. Run the mesh at print bed temperature (for example after a heat
soak), as with the stock fresh mesh.

## Optional: toolhead and chamber light on at power-on

`tools/led_patch.py` changes one 8-byte constant so that the PWM LEDs (toolhead `led1`
and chamber `led2`) start switched on. See the docstring in the script for the two
`user_printer.cfg` lines it needs. It is independent of the adaptive patch;
`app_adaptive_led` contains both.

## Build from source

Everything is rebuilt from source and checked with one script. Tested on Ubuntu 24.04:

- clang and ld.lld 18 (`clang`, `lld`, `llvm` packages), GNU ARM binutils
  (`binutils-arm-linux-gnueabihf`)
- Python 3 with `unicorn` (2.1) and `capstone` (5.0) for the tests and the report
- `curl`, `cpio`, `squashfs-tools`

```
sh tools/get_oc_app.sh
```

```
sh make_all.sh
```

`tools/get_oc_app.sh` downloads the official OC v0.3.0 `update.swu`, checks its
sha256 and extracts the original `/app/app` to `out/app.orig`. `make_all.sh` builds the
code, regenerates the patcher, patches both variants, writes `out/change_report.txt`
(every changed byte with disassembly) and runs the emulator tests. With clang 18.1.3
the output is byte-identical to the release files.

## How it works

The C code in `src/adaptive.c` is compiled freestanding (Thumb, no libc) into two
unused zero areas of the binary and reached through six branch hooks in
`cmd_BED_MESH_CALIBRATE`, `update_config` and `probe_finalize`. It only calls
functions that already exist in the firmware. Details, addresses and the test approach
are in [docs/DESIGN.md](docs/DESIGN.md).

## License

GPL-3.0, see [LICENSE](LICENSE). The printer application is Elegoo's C++ port of
Klipper; Elegoo publishes its source under GPL-3.0 at
[elegooofficial/CentauriCarbon](https://github.com/elegooofficial/CentauriCarbon), and
OpenCentauri's tools and patches are at
[OpenCentauri/cc-fw-tools](https://github.com/OpenCentauri/cc-fw-tools).

This software comes with no warranty. Modifying printer firmware can damage your
printer or prints.
