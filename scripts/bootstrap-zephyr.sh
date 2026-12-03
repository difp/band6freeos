#!/usr/bin/env bash
# Fetch a Zephyr workspace for the Mi Band 6 project.
#
# This only downloads sources and host tools. It never touches a device.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ZEPHYR_DIR="${ZEPHYR_DIR:-$ROOT/.zephyr}"
ZEPHYR_REV="${ZEPHYR_REV:-main}"
VENV="$ROOT/.venv"

need() {
	if ! command -v "$1" >/dev/null 2>&1; then
		echo "missing: $1" >&2
		MISSING=1
	fi
}

MISSING=0
need python3
need git
need cmake
need ninja
need arm-zephyr-eabi-gcc

if [ "$MISSING" -ne 0 ]; then
	cat >&2 <<'EOF'

Install the missing host tools first. On Debian/Ubuntu:

  sudo apt install cmake ninja-build git python3-venv

For the compiler, use the Zephyr SDK (recommended) and source its environment:

  source ~/zephyr-sdk-*/zephyr-env.sh

Getting started:
  https://docs.zephyrproject.org/latest/develop/getting_started/index.html

Nothing was downloaded and no device was touched.
EOF
	exit 1
fi

if [ ! -d "$VENV" ]; then
	python3 -m venv "$VENV"
fi
# shellcheck disable=SC1091
. "$VENV/bin/activate"
python3 -m pip install --quiet --upgrade pip
python3 -m pip install --quiet west

if [ ! -d "$ZEPHYR_DIR/.git" ]; then
	echo "==> west init ($ZEPHYR_REV)"
	west init -m https://github.com/zephyrproject-rtos/zephyr --mr "$ZEPHYR_REV" "$ZEPHYR_DIR"
else
	echo "==> reusing $ZEPHYR_DIR"
fi

echo "==> west update"
(cd "$ZEPHYR_DIR" && west update)

echo "==> west blobs fetch hal_renesas (BLE controller; optional for the first RAM image)"
(cd "$ZEPHYR_DIR" && west blobs fetch hal_renesas) || \
	echo "warning: blob fetch failed; BLE will not build until it succeeds" >&2

echo
echo "Zephyr commit: $(git -C "$ZEPHYR_DIR/zephyr" rev-parse HEAD)"
echo "Done. Build with: $ROOT/scripts/build-firmware.sh"
