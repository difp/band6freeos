# Host toolchain (no root)

The board and the diagnostic app build on this machine with tools installed
entirely in the user's home or `/tmp`. No system packages, no `sudo`.

Tested on 2026-11-27:

| Component | Version |
|---|---|
| Zephyr | `main`, 4.5.99 |
| Zephyr SDK | 1.0.1 (`arm-zephyr-eabi`) |
| CMake | 4.4.5 (PyPI wheel) |
| Ninja | 1.13 (PyPI wheel) |
| West | 1.5.0 (PyPI wheel) |
| Python | 3.14 |

## 1. Host tools

```sh
PREFIX=/tmp/opencode/pylibs
python3 -m pip install --target "$PREFIX" cmake ninja west
python3 -m pip install --target "$PREFIX" \
    pyelftools PyYAML pykwalify jsonschema packaging psutil \
    pyserial semver tqdm anytree tabulate intelhex
export PATH="$PREFIX/bin:$PATH"
export PYTHONPATH="$PREFIX"
```

`pyelftools` is needed by `gen_kobject_list.py`; the rest are the usual
build-time Zephyr requirements.

## 2. Zephyr SDK

`developer.arm.com` is not reachable here, but the SDK is on GitHub. The
minimal tarball downloads the actual ARM toolchain during `setup.sh`.

```sh
cd /tmp/opencode/dl
python3 - <<'EOF'
import urllib.request
url = ("https://github.com/zephyrproject-rtos/sdk-ng/releases/download/"
       "v1.0.1/zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz")
urllib.request.urlretrieve(url, "zephyr-sdk-1.0.1.tar.xz")
EOF
tar -xf zephyr-sdk-1.0.1.tar.xz
cd zephyr-sdk-1.0.1
./setup.sh -t arm-zephyr-eabi -h
export ZEPHYR_SDK_INSTALL_DIR=$PWD
```

Zephyr 4.5 requires SDK 1.x; 0.17 is rejected by `FindZephyr-sdk.cmake`.

## 3. Zephyr workspace

```sh
cd /tmp/opencode
west init -m https://github.com/zephyrproject-rtos/zephyr --mr main zephyr-ws
cd zephyr-ws
west update --narrow -o=--depth=1
```

The update is large (about 7 GB with history). Deleting the `.git` directories
afterwards frees about 1.5 GB and does not affect the build.

## 4. Build the project

```sh
cd miband6-open
export ZEPHYR_DIR=/tmp/opencode/zephyr-ws
export ZEPHYR_SDK_INSTALL_DIR=/tmp/opencode/dl/zephyr-sdk-1.0.1
export PATH=/tmp/opencode/pylibs/bin:$PATH
export PYTHONPATH=/tmp/opencode/pylibs

./scripts/build-firmware.sh
MODE=ram ./scripts/build-firmware.sh
BOARD=da1469x_dk_pro ./scripts/build-firmware.sh
```

`build-firmware.sh` redirects the build through a space-free symlink when the
project path contains spaces; Zephyr's Kconfig step splits `BOARD_ROOT` on
whitespace otherwise.

## Result (2026-11-27)

| Build | Flash | RAM |
|---|---|---|
| `miband6` XIP | 45,656 B | 10,824 B |
| `miband6` RAM (`CONFIG_XIP=n`) | — | 54,968 B |
| `miband6` base-0 (`MODE=zero`) | 45,656 B | 10,824 B |
| `da1469x_dk_pro` | 45,680 B | 10,824 B |

The XIP image links at `0x16010000` (`rom_start`), matching
`slot0_partition`. It is **not** yet a flashable Huami/DA1469x image: the
`Pp` product header and the `Qq` wrapper are still unverified. The RAM image
is the one to try first through GDB, after the band is open.

## Local verification (2026-11-29)

Reproduced from scratch on a machine without a compiler or root, with the
Zephyr version pinned to **v4.2.0** (the first release whose
`soc/renesas/smartbond/soc.yml` lists `da14697`; v4.1.0 only has `da14695`
and `da14699`).

| Component | Version |
|---|---|
| Zephyr | v4.2.0 (`413b789deb3`) |
| Zephyr SDK | 0.17.0 (`arm-zephyr-eabi` 12.2.0) |
| CMake | 3.31.6 (PyPI wheel) |
| Ninja | 1.13.2 (PyPI wheel) |
| West | 1.5.0 |
| Python | 3.14.8 |

Two things that are easy to get wrong:

1. **CMake 4.x does not work with Zephyr 4.1/4.2.** Zephyr's
   `FindZephyr-sdk.cmake` calls `if(ZEPHYR_TOOLCHAIN_VARIANT STREQUAL "")`;
   CMake 4.4 drops the empty argument and fails with
   `Unknown arguments specified`. Install `cmake==3.31.6` instead.
2. **The whole workspace must live outside the project path if that path has
   a space.** The build script already redirects `BOARD_ROOT` and the build
   directory through a space-free symlink, but the Zephyr workspace itself
   (`$ZEPHYR_DIR`) is used directly. Move it, for example:

   ```sh
   mkdir -p ~/miband6-work
   mv .zephyr ~/miband6-work/zephyr
   ln -s ~/miband6-work/zephyr .zephyr
   export ZEPHYR_DIR=~/miband6-work/zephyr
   export TMPDIR=~/miband6-work
   ```

The `&flash0` node needs no `ranges` property: `#address-cells` defaults to 2
on that node, so a three-cell `ranges` is a devicetree error. Partition
offsets are already relative to the flash, as in `da1469x_dk_pro.dts`.

Result with this toolchain:

| Build | Flash | RAM |
|---|---|---|
| `miband6` XIP | 46,516 B | 10,600 B |
| `miband6` base-0 (`MODE=zero`) | 46,516 B | 10,600 B |
| `miband6` RAM (`MODE=ram`, `CONFIG_XIP=n`) | — | 55,688 B |
| `da1469x_dk_pro` hello_world | 24,840 B | 9,312 B |

`MODE=zero WRAP=1` produces a 47,540-byte `zephyr.fw` (payload 46,516 B,
CRC32 `0xa110f724`) and `dfu check-boot` reports `model: base-0`,
stack `0x20002568`, entry `0x2245`, `boot contract: PASS`.
