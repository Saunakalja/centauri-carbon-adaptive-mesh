#!/bin/sh
# Download the official OpenCentauri v0.3.0 update.swu, verify it and extract /app/app
# to out/app.orig. Needs: curl, cpio, unsquashfs (squashfs-tools), sha256sum.
# Alternative: copy /app/app from your own printer (scp root@<printer-ip>:/app/app out/app.orig).
set -e
cd "$(dirname "$0")/.."
URL=https://github.com/OpenCentauri/cc-fw-tools/releases/download/v0.3.0/update.swu
SWU_SHA256=f6c7cc6d2d84925ed2cb5ff64fe7f6c86c35cf3e64b0b497f32a25b2f353ce53
APP_SHA256=515d4d42e811981578e7fa2755efef149498d228ff380c285ee1e83fda7ca907
mkdir -p dl out
[ -f dl/update.swu ] || curl -fL -o dl/update.swu "$URL"
echo "$SWU_SHA256  dl/update.swu" | sha256sum -c -
rm -rf dl/swu dl/rootfs
mkdir dl/swu
(cd dl/swu && cpio -id --quiet rootfs < ../update.swu)
unsquashfs -q -d dl/rootfs dl/swu/rootfs app/app
cp dl/rootfs/app/app out/app.orig
echo "$APP_SHA256  out/app.orig" | sha256sum -c -
