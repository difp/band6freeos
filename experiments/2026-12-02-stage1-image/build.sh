#!/usr/bin/env bash
# Build and test the read-only stage-1 diagnostic.  No hardware is touched.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CC="${CC:-cc}"

echo "== host glue test =="
"$CC" -std=c99 -Wall -Wextra -Werror -O2 -DMIBAND6_STAGE1_DIAG_HOST \
	-I "$ROOT/firmware/app/src" \
	-I "$ROOT/experiments/2026-11-30-decompressor-overflow" \
	"$ROOT/firmware/app/src/stage1_diag.c" \
	"$ROOT/experiments/2026-11-30-decompressor-overflow/qspi_stage1.c" \
	"$HERE/stage1_diag_test.c" -o /tmp/stage1_diag_test
/tmp/stage1_diag_test

echo
echo "== stage-1 image (base-0 Qq) =="
MODE=stage1 WRAP=1 "$ROOT/scripts/build-firmware.sh"
