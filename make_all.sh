#!/bin/sh
# Rebuild everything from source, patch both variants, write the change report and run
# the emulator tests. Input: original OC 0.3.0 /app/app at out/app.orig
# (tools/get_oc_app.sh downloads and extracts it).
set -e
cd "$(dirname "$0")"
echo "515d4d42e811981578e7fa2755efef149498d228ff380c285ee1e83fda7ca907  out/app.orig" | sha256sum -c -
sh src/build.sh
python3 -I src/make_patcher.py build/adaptive_patch.py
if cmp -s build/adaptive_patch.py adaptive_patch.py; then
    echo "adaptive_patch.py: rebuilt patcher is identical to the committed one"
else
    echo "NOTE: rebuilt build/adaptive_patch.py differs from the committed adaptive_patch.py"
fi
python3 -I tools/led_patch.py out/app.orig out/app.led
python3 -I build/adaptive_patch.py out/app.orig out/app_adaptive
python3 -I build/adaptive_patch.py out/app.led out/app_adaptive_led
python3 -I src/make_report.py out/app.orig out/app_adaptive build/cave.elf out/change_report.txt
for v in app_adaptive app_adaptive_led; do
    if ! python3 test/test_adaptive.py out/$v out/app.orig > out/test_output_$v.txt 2>&1; then
        grep FAIL out/test_output_$v.txt; tail -1 out/test_output_$v.txt; exit 1
    fi
    echo "$v: $(tail -1 out/test_output_$v.txt)"
done
(cd out && sha256sum app.orig app.led app_adaptive app_adaptive_led)
