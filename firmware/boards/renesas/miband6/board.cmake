# Xiaomi Mi Band 6 board runners

# Copyright (c) 2026 Mi Band 6 Open contributors
# SPDX-License-Identifier: Apache-2.0

# Read-only first: use J-Link for dumps, OTP reads and RAM loads.
board_runner_args(jlink --device=DA14697)
include(${ZEPHYR_BASE}/boards/common/jlink.board.cmake)

# ezFlashCLI can write flash only after the image layout has been validated on
# a dev kit. Uncomment when the recovery path is proven.
#
# board_runner_args(ezflashcli)
# include(${ZEPHYR_BASE}/boards/common/ezflashcli.board.cmake)
