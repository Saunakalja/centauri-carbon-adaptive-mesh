# Install over ssh

Only `/app/app` is replaced. Nothing else on the printer changes. You need ssh access
to the printer (OpenCentauri 0.3.0 provides it). Replace `<printer-ip>` with your
printer's IP address.

Run each command on its own. "Printer" means an ssh session on the printer, "PC"
means a terminal on your computer.

## 1. Check the current application (printer)

```
sha256sum /app/app
```

Pick the file to install:

| Current sha256 | Install | Expected sha256 after install |
| --- | --- | --- |
| `515d4d42e811981578e7fa2755efef149498d228ff380c285ee1e83fda7ca907` (stock OC 0.3.0) | `app_adaptive` | `cf0a5dfe254174f39acf58a42283abbb5863d0e5cd393164257e5ba252b60c40` |
| `a11b2a3c97f82a675b461a70aa0efd2b1ba2fb02003aca77dd7160e90b5ddde3` (OC 0.3.0 + LED patch) | `app_adaptive_led` | `d8c821960ac226b133d75b364dfdb550cd4583bb20706b9fed6c3442277b9a50` |

If your sha256 is something else, stop. Alternatively make your own file with
`python3 adaptive_patch.py app app_adaptive` from a copy of your `/app/app`; the
patcher refuses anything it does not recognise.

The commands below use `app_adaptive`. For the LED variant use `app_adaptive_led`
everywhere instead.

## 2. Back up the configuration to your PC (PC)

```
scp -r root@<printer-ip>:/board-resource ./board-resource-backup
```

## 3. Back up the current application (printer)

```
cp -p /app/app /user-resource/app.before_adaptive && sha256sum /user-resource/app.before_adaptive
```

The sha256 must match step 1.

## 4. Copy the new file to the printer (PC, in the folder with the file)

```
scp app_adaptive root@<printer-ip>:/user-resource/app_adaptive
```

If scp complains about sftp, add `-O` right after `scp`.

## 5. Check the copied file (printer)

```
sha256sum /user-resource/app_adaptive
```

Compare with the table in step 1.

## 6. Replace the application (printer)

```
cp /user-resource/app_adaptive /app/app.new && chmod 755 /app/app.new && mv /app/app.new /app/app && sync && sha256sum /app/app
```

```
reboot
```

## 7. Slicer

Change the start G-code and the adaptive bed mesh settings as described in the
[README](README.md#slicer-setup-orcaslicer).

## 8. First tests

1. Print once with your old start G-code (without `ADAPTIVE`). Everything should work
   exactly as before.
2. Print a small object with the new start G-code line. The printer should probe only
   the object's area (4 × 4 to 6 × 6 points with OrcaSlicer).
3. Look for the log lines (printer):

```
grep -a -r "ADAPTIVE" /board-resource/log*
```

A successful run logs three lines, for example:

```
/board-resource/log2:[bed_mesh][354][Info][1701577]:ADAPTIVE=1 requested X 101.678..138.323 Y 109.677..146.323, 4x4
/board-resource/log2:[bed_mesh][414][Info][1701696]:ADAPTIVE mesh 4x4 X 101.678..138.323 Y 109.677..146.323
/board-resource/log2:[bed_mesh][423][Info][1789243]:ADAPTIVE mesh active (RAM only, profile not saved)
```

The number in the file name changes as the firmware rotates its logs.

If a parameter is wrong (for example a slicer placeholder was not replaced), the
printer stops before probing, the same way as on a probing error. The screen then shows
ErrorCode 502 ("Leveling sensor data collection error"), and the log has the real
reason on a line `ADAPTIVE error: ...`.

## Optional: lights on at power-on (LED variant only)

`app_adaptive_led` also switches the toolhead light (`led1`) and chamber light
(`led2`) on at boot. It needs two settings in `/board-resource/user_printer.cfg`.
First check that the file has no LED sections yet (the output must be empty):

```
grep -n "^\[led" /board-resource/user_printer.cfg
```

Then add them (printer; they take effect at the next reboot):

```
printf '\n[led led1]\ninitial_RED : 1\n\n[led led2]\ninitial_RED : 1\n' >> /board-resource/user_printer.cfg
```

## Restore the original

Same swap from the backup (printer):

```
cp /user-resource/app.before_adaptive /app/app.new && chmod 755 /app/app.new && mv /app/app.new /app/app && sync && sha256sum /app/app
```

```
reboot
```

ssh starts before the printer application, so you can restore even if the application
does not start. To keep the application from starting at the next boot, run
`touch /app/noapp.kill` first and reboot. Reinstalling OC 0.3.0 from USB also restores
the original application.

Note: the `force_upgrade.bin` USB recovery of OC 0.3.0 does not work as a fallback here,
because `/app/force-upgrade` needs an `openssl` binary that the 0.3.0 root filesystem
does not contain.

A firmware update or an OpenCentauri reinstall removes the patch (the overlay
filesystem is cleared). Install it again with the same steps if needed.
