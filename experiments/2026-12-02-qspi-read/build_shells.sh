#!/bin/sh
# Assemble the G1 shells and run the offline Unicorn checks.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
TOOL=${ARM_TOOLCHAIN:-/home/ordin/zephyr-sdk-0.17.0/arm-zephyr-eabi/bin}

for name in audit_shell write_shell upload_shell probe_shell bulk_shell qspi_probe_shell; do
    "$TOOL/arm-zephyr-eabi-as" -mcpu=cortex-m33 -mthumb \
        -o "/tmp/$name.o" "$HERE/$name.S"
    "$TOOL/arm-zephyr-eabi-objcopy" -O binary -j .text \
        "/tmp/$name.o" "$HERE/$name.bin"
    printf '%s: %s bytes\n' "$name.bin" "$(stat -c%s "$HERE/$name.bin")"
done

# Same shell, 52 752-byte window for the chainloader stage-1 image.
"$TOOL/arm-zephyr-eabi-as" -mcpu=cortex-m33 -mthumb --defsym IMG_SIZE=52752 \
    -o /tmp/bulk_shell_boot.o "$HERE/bulk_shell.S"
"$TOOL/arm-zephyr-eabi-objcopy" -O binary -j .text \
    /tmp/bulk_shell_boot.o "$HERE/bulk_shell_boot.bin"
printf '%s: %s bytes\n' "bulk_shell_boot.bin" \
    "$(stat -c%s "$HERE/bulk_shell_boot.bin")"

echo
python3 "$HERE/test_shells.py"
echo
python3 "$HERE/test_fuse.py"
echo
python3 "$HERE/test_qspi_probe_shell.py"
echo
python3 "$HERE/test_bulk_boot.py"
