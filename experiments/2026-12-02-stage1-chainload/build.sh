#!/usr/bin/env bash
# Offline build and tests for the stage-1 chainloader image.
#
#   ./build.sh
#
# Nothing here touches the band.  The resulting .fw is an offline artifact;
# it must not be written until the QSPI write HAL has been proven live.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CC="${CC:-cc}"
STAGE1="$ROOT/experiments/2026-11-30-decompressor-overflow"
CMAC="$ROOT/experiments/2026-11-28-cmac"
SDK="${ZEPHYR_SDK_INSTALL_DIR:-/home/ordin/zephyr-sdk-0.17.0}"
ARM_BIN="${ARM_TOOLCHAIN:-$SDK/arm-zephyr-eabi/bin}"

echo "== host tests: chainloader contract =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror -I "$STAGE1" \
    "$STAGE1/qspi_stage1.c" "$STAGE1/qspi_stage1_boot.c" \
    "$HERE/stage1_boot_test.c" -o /tmp/stage1_boot_test
/tmp/stage1_boot_test

echo
echo "== host tests: BLE HCI bring-up over CMI =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror -I "$CMAC" -I "$HERE" \
    "$HERE/ble_hci_test.c" "$HERE/ble_hci.c" "$CMAC/cmac_cmi.c" \
    -o /tmp/ble_hci_test
/tmp/ble_hci_test

echo
echo "== host tests: ATT/GATT client =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror -I "$CMAC" -I "$HERE" \
    "$HERE/ble_att_test.c" "$HERE/ble_att.c" "$CMAC/cmac_cmi.c" \
    -o /tmp/ble_att_test
/tmp/ble_att_test

echo
echo "== host tests: GATT server =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror -I "$CMAC" -I "$HERE" \
    "$HERE/ble_gatts_test.c" "$HERE/ble_gatts.c" "$CMAC/cmac_cmi.c" \
    -o /tmp/ble_gatts_test
/tmp/ble_gatts_test

echo
echo "== host tests: BLE firmware transfer =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror -I "$CMAC" -I "$HERE" \
    "$HERE/ble_dfu_test.c" "$HERE/ble_dfu.c" "$HERE/ble_gatts.c" \
    "$CMAC/cmac_cmi.c" -o /tmp/ble_dfu_test
/tmp/ble_dfu_test

echo
echo "== host tests: NVMS record reader =="
"$CC" -std=c99 -O2 -Wall -Wextra -Werror \
    "$ROOT/experiments/2026-12-03-nvms/nvms_record.c" \
    "$ROOT/experiments/2026-12-03-nvms/nvms_record_test.c" \
    -o /tmp/nvms_record_test
/tmp/nvms_record_test

echo
echo "== host tests: live partition-2 dump =="
CC="$CC" python3 "$ROOT/experiments/2026-12-03-nvms/test_live_dump.py"

echo
echo "== firmware map: NVMS records =="
PAYLOAD="${PAYLOAD_BIN:-/tmp/opencode/payload.bin}"
if [ -f "$PAYLOAD" ]; then
    python3 "$ROOT/experiments/2026-12-03-nvms/verify_map.py" "$PAYLOAD"
    echo
    echo "== Unicorn: stock NVMS reads vs MIT reader =="
    CC="$CC" python3 "$ROOT/experiments/2026-12-03-nvms/test_stock_nvms.py" "$PAYLOAD"
else
    echo "skipped: $PAYLOAD not found"
fi

echo
echo "== Unicorn: chainload trampoline =="
python3 "$HERE/test_stage1_jump.py" "$ARM_BIN"

echo
echo "== Unicorn: full boot path =="
python3 "$HERE/test_full_boot.py" "$ARM_BIN" "$CC"

echo
echo "== RAM rehearsal: build OS image and BLE upload shells =="
python3 "$ROOT/experiments/2026-12-02-qspi-read/live_ramboot.py" --stage plan

echo
echo "== firmware image =="
cd "$ROOT"
MODE=stage1-boot WRAP=1 ./scripts/build-firmware.sh

ELF="/tmp/miband6-build/miband6-stage1-boot/zephyr/zephyr.elf"
FW="/tmp/miband6-build/miband6-stage1-boot/zephyr.fw"

echo
echo "== ARM compile: ATT/GATT client =="
"$ARM_BIN/arm-zephyr-eabi-gcc" -mcpu=cortex-m33 -mthumb -nostdlib \
    -ffreestanding -fno-builtin -fno-stack-protector -O2 -Wall -Wextra \
    -I "$CMAC" -I "$HERE" -c "$HERE/ble_att.c" -o /tmp/ble_att_arm.o

echo
echo "== ARM compile: GATT server =="
"$ARM_BIN/arm-zephyr-eabi-gcc" -mcpu=cortex-m33 -mthumb -nostdlib \
    -ffreestanding -fno-builtin -fno-stack-protector -O2 -Wall -Wextra \
    -I "$CMAC" -I "$HERE" -c "$HERE/ble_gatts.c" -o /tmp/ble_gatts_arm.o

echo
echo "== ARM compile: BLE firmware transfer =="
"$ARM_BIN/arm-zephyr-eabi-gcc" -mcpu=cortex-m33 -mthumb -nostdlib \
    -ffreestanding -fno-builtin -fno-stack-protector -O2 -Wall -Wextra \
    -I "$CMAC" -I "$HERE" -c "$HERE/ble_dfu.c" -o /tmp/ble_dfu_arm.o

echo
echo "== RAM vector table =="
python3 "$ROOT/experiments/2026-12-02-qspi-write/check_ram_ivt.py" \
    "$ELF" "$ARM_BIN/arm-zephyr-eabi-objdump"

cp "$FW" "$HERE/stage1-boot.fw"

echo
echo "== slot-A image layout =="
python3 "$HERE/slot_image.py" build \
    --stage1 "$HERE/stage1-boot.fw" \
    --os /tmp/opencode/stage1-full-boot/os_skeleton.fw \
    -o /tmp/opencode/stage1-slot-a.bin
python3 "$HERE/test_slot_image.py" \
    "$HERE/stage1-boot.fw" /tmp/opencode/stage1-full-boot/os_skeleton.fw

echo
echo "artifact: $HERE/stage1-boot.fw"
sha256sum "$HERE/stage1-boot.fw"
