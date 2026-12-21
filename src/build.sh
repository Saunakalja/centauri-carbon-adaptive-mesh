#!/bin/sh
# Build the code cave blobs for the adaptive bed mesh patch.
set -e
cd "$(dirname "$0")"
OUT=../build
mkdir -p $OUT
COMMON="--target=armv7a-linux-gnueabihf -march=armv7-a -mfpu=vfpv3-d16 -mfloat-abi=hard -Oz \
 -ffreestanding -fno-builtin -nostdlib -fno-pic -fno-pie -fno-stack-protector -fno-exceptions \
 -fno-unwind-tables -fno-asynchronous-unwind-tables -fno-jump-tables -mno-unaligned-access \
 -Wall -Wextra -Werror"
clang $COMMON -mthumb -ffunction-sections -fdata-sections -c adaptive.c -o $OUT/adaptive.o
clang $COMMON -marm -c stubs.S -o $OUT/stubs.o
# the C code must not have writable data or calls to anything but absolute addresses
if llvm-readelf -SW $OUT/adaptive.o | grep -E '\.(data|bss)' ; then echo "data/bss not allowed"; exit 1; fi
ld.lld -T cave.ld --no-pie -static --no-undefined -o $OUT/cave.elf $OUT/stubs.o $OUT/adaptive.o
llvm-objcopy -O binary --only-section=.cave_a $OUT/cave.elf $OUT/cave_a.bin
llvm-objcopy -O binary --only-section=.cave_b $OUT/cave.elf $OUT/cave_b.bin
llvm-nm -n $OUT/cave.elf > $OUT/cave.map
