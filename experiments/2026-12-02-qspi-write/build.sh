#!/usr/bin/env bash
# Build and test the portable QSPI write driver.  No hardware is touched and
# nothing is linked into an installable image.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CC="${CC:-cc}"
SDK="${ZEPHYR_SDK_INSTALL_DIR:-/home/ordin/zephyr-sdk-0.17.0}"
ARM_CC="${ARM_CC:-$SDK/arm-zephyr-eabi/bin/arm-zephyr-eabi-gcc}"
ARM_OBJDUMP="${ARM_OBJDUMP:-$SDK/arm-zephyr-eabi/bin/arm-zephyr-eabi-objdump}"
INC=(-I "$HERE" -I "$ROOT/experiments/2026-11-30-decompressor-overflow")
STAGE1="$ROOT/experiments/2026-11-30-decompressor-overflow/qspi_stage1.c"

echo "== host tests: driver =="
"$CC" -std=c99 -Wall -Wextra -Werror -O2 "${INC[@]}" \
	"$HERE/qspi_hal.c" "$HERE/qspi_model.c" "$HERE/qspi_hal_test.c" \
	"$STAGE1" -o /tmp/qspi_hal_test
/tmp/qspi_hal_test

echo
echo "== host tests: critical section =="
"$CC" -std=c99 -Wall -Wextra -Werror -O2 "${INC[@]}" \
	"$HERE/qspi_hal.c" "$HERE/qspi_model.c" "$HERE/qspi_critical.c" \
	"$HERE/qspi_critical_test.c" -o /tmp/qspi_critical_test
/tmp/qspi_critical_test

echo
echo "== host tests: write-capable stage-1 glue =="
"$CC" -std=c99 -Wall -Wextra -Werror -O2 "${INC[@]}" \
	-I "$ROOT/firmware/app/src" -DMIBAND6_STAGE1_DIAG_HOST=1 \
	-DMIBAND6_STAGE1_WRITE=1 \
	"$HERE/qspi_hal.c" "$HERE/qspi_model.c" \
	"$HERE/stage1_write_test.c" \
	"$ROOT/firmware/app/src/stage1_diag.c" "$STAGE1" \
	-o /tmp/stage1_write_test
/tmp/stage1_write_test

if [ ! -x "$ARM_CC" ]; then
	echo
	echo "arm toolchain not found at $ARM_CC; skipping the object checks" >&2
	exit 0
fi

echo
echo "== Cortex-M33 object checks =="
RAMFUNC='__attribute__((section(".ramfunc")))'
for src in qspi_hal.c qspi_critical.c qspi_hal_board.c; do
	"$ARM_CC" -mcpu=cortex-m33 -mthumb -Os -std=c99 -Wall -Wextra -Werror \
		"${INC[@]}" -DQSPI_RAMFUNC="$RAMFUNC" -DQSPI_RAMDATA="$RAMFUNC" \
		-c "$HERE/$src" -o "/tmp/${src%.c}_arm.o"
done

for obj in /tmp/qspi_hal_arm.o /tmp/qspi_critical_arm.o; do
	if "$ARM_OBJDUMP" -t "$obj" | grep -q ' F \.text'; then
		echo "FAIL: $obj left a function in .text; it would run from XIP" >&2
		"$ARM_OBJDUMP" -t "$obj" | grep ' F \.text' >&2
		exit 1
	fi
done
echo "  PASS: every qspi_hal.c / qspi_critical.c function is in .ramfunc"
"$ARM_OBJDUMP" -h /tmp/qspi_hal_arm.o | grep -E '^\s+[0-9]+ \.ramfunc'
"$ARM_OBJDUMP" -h /tmp/qspi_critical_arm.o | grep -E '^\s+[0-9]+ \.ramfunc'
"$ARM_OBJDUMP" -h /tmp/qspi_hal_board_arm.o | grep -E '^\s+[0-9]+ \.ramfunc'
echo "  PASS: board glue compiles for cortex-m33"
echo
echo "note: the RAM vector table and the naked exception stub are Zephyr-only;"
echo "      verify them on the built image with check_ram_ivt.py."

if [ -n "${STAGE1_WRITE_ELF:-}" ] && [ -f "$STAGE1_WRITE_ELF" ]; then
	echo
	echo "== Unicorn replay of the compiled .ramfunc =="
	python3 "$HERE/replay_ramfunc.py" "$STAGE1_WRITE_ELF" "$ARM_OBJDUMP"

	echo
	echo "== compiled poll cost vs the timeout budget =="
	python3 "$HERE/timing_budget.py" "$STAGE1_WRITE_ELF" "$ARM_OBJDUMP"
else
	echo
	echo "tip: STAGE1_WRITE_ELF=<build>/zephyr/zephyr.elf ./build.sh"
	echo "     also replays the compiled write path under Unicorn and"
	echo "     checks the poll-count timeouts against the real code."
fi
