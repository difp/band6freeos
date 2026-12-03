#!/usr/bin/env bash
# Build the Mi Band 6 diagnostic image.
#
#   ./scripts/build-firmware.sh               # XIP image (flash layout)
#   MODE=ram ./scripts/build-firmware.sh      # SRAM image for GDB load
#   MODE=stage1 ./scripts/build-firmware.sh   # read-only stage-1 diagnostic
#   MODE=stage1 STAGE1_WRITE=1 ./scripts/build-firmware.sh
#                                             # link the QSPI write HAL
#                                             # (inert until armed)
#   MODE=stage1-boot ./scripts/build-firmware.sh
#                                             # chainloader boot image
#                                             # (offline; do not flash yet)
#   BOARD=da1469x_dk_pro ./scripts/build-firmware.sh
#
# Building does not program anything.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ZEPHYR_DIR="${ZEPHYR_DIR:-$ROOT/.zephyr}"
# Zephyr's generated ninja rules do not escape spaces in every -imacros
# path, so ZEPHYR_BASE must not contain one.  The workspace is usually a
# symlink to a space-free directory; resolve it, and fall back to a /tmp
# symlink only if the real path still has spaces.
if [[ "$ZEPHYR_DIR" == *" "* ]]; then
	RESOLVED_ZEPHYR="$(readlink -f "$ZEPHYR_DIR")"
	if [[ "$RESOLVED_ZEPHYR" != *" "* ]]; then
		ZEPHYR_DIR="$RESOLVED_ZEPHYR"
	else
		SAFE_ZEPHYR="${TMPDIR:-/tmp}/miband6-zephyr"
		ln -sfn "$RESOLVED_ZEPHYR" "$SAFE_ZEPHYR"
		ZEPHYR_DIR="$SAFE_ZEPHYR"
	fi
fi
BOARD="${BOARD:-miband6}"
MODE="${MODE:-xip}"
# MODE=stage1 with STAGE1_WRITE=1 builds the inert write-capable diagnostic.
# It still refuses every write until stage1_diag_arm(1); do not run it live
# without separate owner approval.
STAGE1_WRITE="${STAGE1_WRITE:-0}"
BUILD_SUFFIX="$MODE"
if [ "$MODE" = "stage1" ] && [ "$STAGE1_WRITE" = "1" ]; then
	BUILD_SUFFIX="stage1-write"
fi
BUILD_DIR="${BUILD_DIR:-$ROOT/build/$BOARD-$BUILD_SUFFIX}"

# Zephyr's CMake config breaks on paths with spaces. Build from a symlink in
# a space-free directory when the project lives under one.
FW_DIR="$ROOT/firmware"
if [[ "$FW_DIR" == *" "* ]]; then
	SAFE_FW_DIR="${TMPDIR:-/tmp}/miband6-firmware"
	ln -sfn "$FW_DIR" "$SAFE_FW_DIR"
	FW_DIR="$SAFE_FW_DIR"
fi
if [[ "$BUILD_DIR" == *" "* ]]; then
	BUILD_DIR="${TMPDIR:-/tmp}/miband6-build/$BOARD-$BUILD_SUFFIX"
fi

if [ ! -d "$ZEPHYR_DIR/zephyr" ]; then
	echo "Zephyr workspace not found in $ZEPHYR_DIR" >&2
	echo "Run $ROOT/scripts/bootstrap-zephyr.sh first." >&2
	exit 1
fi

if [ -z "${ZEPHYR_SDK_INSTALL_DIR:-}" ]; then
	echo "warning: ZEPHYR_SDK_INSTALL_DIR is not set; the build needs a Zephyr SDK" >&2
fi

if [ -f "$ROOT/.venv/bin/activate" ]; then
	# shellcheck disable=SC1091
	. "$ROOT/.venv/bin/activate"
fi

export ZEPHYR_BASE="$ZEPHYR_DIR/zephyr"

EXTRA=()
if [ "$MODE" = "ram" ]; then
	EXTRA+=("-DEXTRA_CONF_FILE=ram.conf")
elif [ "$MODE" = "zero" ]; then
	EXTRA+=("-DEXTRA_CONF_FILE=$FW_DIR/app/zero-base.conf")
	EXTRA+=("-DEXTRA_DTC_OVERLAY_FILE=$FW_DIR/app/zero-base.overlay")
elif [ "$MODE" = "stage1" ]; then
	EXTRA+=("-DEXTRA_CONF_FILE=$FW_DIR/app/zero-base.conf")
	EXTRA+=("-DEXTRA_DTC_OVERLAY_FILE=$FW_DIR/app/zero-base.overlay")
	EXTRA+=("-DMIBAND6_STAGE1_DIAG=ON")
	EXTRA+=("-DMIBAND6_STAGE1_DIR=$ROOT/experiments/2026-11-30-decompressor-overflow")
	if [ "$STAGE1_WRITE" = "1" ]; then
		EXTRA+=("-DMIBAND6_STAGE1_WRITE=ON")
		EXTRA+=("-DMIBAND6_QSPI_WRITE_DIR=$ROOT/experiments/2026-12-02-qspi-write")
	fi
elif [ "$MODE" = "stage1-boot" ]; then
	EXTRA+=("-DEXTRA_CONF_FILE=$FW_DIR/app/zero-base.conf")
	EXTRA+=("-DEXTRA_DTC_OVERLAY_FILE=$FW_DIR/app/zero-base.overlay")
	EXTRA+=("-DMIBAND6_STAGE1_BOOT=ON")
	EXTRA+=("-DMIBAND6_STAGE1_DIR=$ROOT/experiments/2026-11-30-decompressor-overflow")
	EXTRA+=("-DMIBAND6_QSPI_WRITE_DIR=$ROOT/experiments/2026-12-02-qspi-write")
elif [ "$MODE" != "xip" ]; then
	echo "MODE must be 'xip', 'ram', 'zero', 'stage1' or 'stage1-boot'" >&2
	exit 2
fi

# Run inside the west workspace so the build extension is discovered. The
# application itself stays outside the workspace and is passed by absolute path.
(
	cd "$ZEPHYR_DIR"
	west build -p always -b "$BOARD" -d "$BUILD_DIR" "$FW_DIR/app" -- \
		-DBOARD_ROOT="$FW_DIR" "${EXTRA[@]}"
)

echo
echo "build: $BUILD_DIR"
echo "elf:   $BUILD_DIR/zephyr/zephyr.elf"
if [ -f "$BUILD_DIR/zephyr/zephyr.bin" ]; then
	echo "bin:   $BUILD_DIR/zephyr/zephyr.bin"
fi

if [ "${WRAP:-0}" = "1" ]; then
	if PYTHONPATH="$ROOT/tools/src" python3 -c "import miband6lab" 2>/dev/null; then
		PYTHONPATH="$ROOT/tools/src${PYTHONPATH:+:$PYTHONPATH}" \
			python3 -m miband6lab dfu build "$BUILD_DIR/zephyr/zephyr.bin" \
			-o "$BUILD_DIR/zephyr.fw" --version "${FW_VERSION:-0.1.0.0}"
		echo
		if ! PYTHONPATH="$ROOT/tools/src${PYTHONPATH:+:$PYTHONPATH}" \
			python3 -m miband6lab dfu check-boot "$BUILD_DIR/zephyr.fw"; then
			echo >&2
			echo "error: the image does not satisfy the boot contract." >&2
			echo "       Do not flash it: the band would not start it." >&2
			exit 3
		fi
		echo
		echo "warning: $BUILD_DIR/zephyr.fw is a Qq container, not yet a proven"
		echo "         flashable image. The IVT / base-0 boot contract is still"
		echo "         unverified on hardware; a Huami update patches the product"
		echo "         header itself. See docs/image-format.md and docs/boot-chain.md."
	else
		echo "warning: WRAP=1 needs tools/src on PYTHONPATH; skipped wrapping" >&2
	fi
fi
if [ "$MODE" = "ram" ]; then
	echo
	echo "RAM image: load it with GDB, never with a flash runner."
	echo "  JLinkGDBServer -device DA14697 -if SWD -speed 4000"
	echo "  arm-zephyr-eabi-gdb $BUILD_DIR/zephyr/zephyr.elf"
	echo "  (gdb) source $ROOT/scripts/jlink/ramboot.gdb"
fi
