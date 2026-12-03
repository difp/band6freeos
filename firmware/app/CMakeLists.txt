# Copyright (c) 2026 Mi Band 6 Open contributors
# SPDX-License-Identifier: Apache-2.0

cmake_minimum_required(VERSION 3.20.0)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(miband6_app)

target_sources(app PRIVATE src/main.c)

# Optional read-only stage-1 diagnostic (MODE=stage1 in
# scripts/build-firmware.sh).  The glue refuses every program/erase, so the
# resulting image can read Pp and report the boot decision but cannot write
# flash.
option(MIBAND6_STAGE1_DIAG "Build the read-only stage-1 diagnostic" OFF)
if(MIBAND6_STAGE1_DIAG)
  if(NOT DEFINED MIBAND6_STAGE1_DIR OR MIBAND6_STAGE1_DIR STREQUAL "")
    set(MIBAND6_STAGE1_DIR
        "${CMAKE_CURRENT_SOURCE_DIR}/../../experiments/2026-11-30-decompressor-overflow")
  endif()
  if(NOT EXISTS "${MIBAND6_STAGE1_DIR}/qspi_stage1.c")
    message(FATAL_ERROR "qspi_stage1.c not found in ${MIBAND6_STAGE1_DIR}")
  endif()
  target_sources(app PRIVATE
    src/stage1_diag.c
    "${MIBAND6_STAGE1_DIR}/qspi_stage1.c")
  target_include_directories(app PRIVATE "${MIBAND6_STAGE1_DIR}")
  target_compile_definitions(app PRIVATE MIBAND6_STAGE1_DIAG=1)
endif()

# Optional write-capable stage-1 build.  It links the QSPI HAL, but the glue
# keeps program/erase refused until stage1_diag_arm(1); the diagnostic main()
# never arms it.  Do not combine with a live run without owner approval.
option(MIBAND6_STAGE1_WRITE
       "Link the QSPI write HAL into the stage-1 diagnostic (inert until armed)" OFF)

# Stage-1 chainloader boot image: the ROM enters this from the custom slot,
# it validates the OS and the factory CMAC source, counts the attempt and
# jumps to the OS.  It links the QSPI HAL because the counter and rollback
# require writes; building it does not touch the band.
option(MIBAND6_STAGE1_BOOT "Build the stage-1 chainloader boot image" OFF)
if(MIBAND6_STAGE1_BOOT)
  if(NOT DEFINED MIBAND6_STAGE1_DIR OR MIBAND6_STAGE1_DIR STREQUAL "")
    set(MIBAND6_STAGE1_DIR
        "${CMAKE_CURRENT_SOURCE_DIR}/../../experiments/2026-11-30-decompressor-overflow")
  endif()
  if(NOT DEFINED MIBAND6_QSPI_WRITE_DIR OR MIBAND6_QSPI_WRITE_DIR STREQUAL "")
    set(MIBAND6_QSPI_WRITE_DIR
        "${CMAKE_CURRENT_SOURCE_DIR}/../../experiments/2026-12-02-qspi-write")
  endif()
  foreach(f "${MIBAND6_STAGE1_DIR}/qspi_stage1.c"
            "${MIBAND6_STAGE1_DIR}/qspi_stage1_boot.c"
            "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal.c"
            "${MIBAND6_QSPI_WRITE_DIR}/qspi_critical.c"
            "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal_board.c")
    if(NOT EXISTS "${f}")
      message(FATAL_ERROR "${f} not found")
    endif()
  endforeach()
  target_sources(app PRIVATE
    src/stage1_boot_glue.c
    src/stage1_jump.S
    "${MIBAND6_STAGE1_DIR}/qspi_stage1.c"
    "${MIBAND6_STAGE1_DIR}/qspi_stage1_boot.c"
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal.c"
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_critical.c"
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal_board.c")
  target_include_directories(app PRIVATE
    "${MIBAND6_STAGE1_DIR}" "${MIBAND6_QSPI_WRITE_DIR}")
  target_compile_definitions(app PRIVATE
    MIBAND6_STAGE1_BOOT=1
    QSPI_RAMFUNC=__ramfunc)
endif()

if(MIBAND6_STAGE1_WRITE)
  if(NOT MIBAND6_STAGE1_DIAG)
    message(FATAL_ERROR "MIBAND6_STAGE1_WRITE requires MIBAND6_STAGE1_DIAG")
  endif()
  if(NOT DEFINED MIBAND6_QSPI_WRITE_DIR OR MIBAND6_QSPI_WRITE_DIR STREQUAL "")
    set(MIBAND6_QSPI_WRITE_DIR
        "${CMAKE_CURRENT_SOURCE_DIR}/../../experiments/2026-12-02-qspi-write")
  endif()
  if(NOT EXISTS "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal.c")
    message(FATAL_ERROR "qspi_hal.c not found in ${MIBAND6_QSPI_WRITE_DIR}")
  endif()
  target_sources(app PRIVATE
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal.c"
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_critical.c"
    "${MIBAND6_QSPI_WRITE_DIR}/qspi_hal_board.c")
  target_include_directories(app PRIVATE "${MIBAND6_QSPI_WRITE_DIR}")
  target_compile_definitions(app PRIVATE
    MIBAND6_STAGE1_WRITE=1
    QSPI_RAMFUNC=__ramfunc)
endif()
