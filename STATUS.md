# Status

Updated: 2026-12-04.

## Done

- [x] Project survey and feasibility report (`../miband6-opensource-review.md`).
- [x] Hardware BOM reconstructed from public teardowns.
- [x] Security model documented: DA1469x OTP, Secure Boot, `FORCE_DEBUGGER_OFF`,
      DaBootZone CVEs.
- [x] Host-side parser for Huami images and DA1469x product/image headers.
- [x] 189 unit tests with synthetic fixtures; all pass
      (`cd tools && python3 -m unittest discover -s tests -v`).
- [x] OTP configuration-script parser with a secure-boot/debug decision report.
- [x] Official firmware 1.0.6.20 and resource 59 analyzed: `Qq` container,
      payload CRC, `HMFWSIGN` trailer, 64-byte signature.
- [x] Signature scheme recovered: ECDSA secp256k1 + SHA-256, raw r||s,
      signed range includes the 32-byte `HMFWSIGN` header, public key at
      payload `0x18fa87`.
- [x] DFU signature gate corrected (2026-11-28): the band itself verifies
      `HMFWSIGN` (ECDSA, embedded public key) in `D5`; only then does the
      state machine allow `D6`. The earlier "skip validate" bypass was wrong.
      See [docs/signature-and-bypass.md](docs/signature-and-bypass.md).
- [x] Signature verification implemented (`secp256k1.py`); official 1.0.6.20
      reports `valid`, patched images report `INVALID`.
- [x] Live `type 0x82` delivery (2026-11-30): a 0x2420-byte probe passed `D5`
      (CRC computed over the staged file read back from the slot), and `D6`
      returned the expected `0x56` error. The band stayed on `V1.0.6.20`;
      only the inactive slot was written.
- [x] Resource `v59` forced and D6 proven (2026-12-01): the official
      `PANGU_L_59.res` is `RES_COMPRESSED` (`type 0x82`, `NERES` at offset 9,
      version `0x3b` at offset 14). A full 2,854,086-byte upload plus `D5`
      returned `10 d5 01` in 1.5 s (the band CRC-read the staged area back),
      so the staging area holds the official file. `D6` of a 4-block prefix
      of real v59 data (12,737 bytes) returned `10 d6 01` in ~0.2 s, proving
      the `0x545b8` -> `0x54d40` decompressor writes resource sectors 0..3
      and reports success. A full 2235-block `D6` does not answer within
      900 s or 2400 s and shows no flash drain, so the whole-partition
      rewrite stalls somewhere after sector 3; the exploit only writes
      sector 0 (identical v59 bytes) and is unaffected. See
      [AUDIT §T](experiments/2026-11-30-decompressor-overflow/AUDIT.md) and
      `live_d6.py` / `trace_d6.py`.

- [x] `.bss` hijack + RAM shellcode, full offline chain (2026-11-30): the
      `0x82` overflow reaches `*0x2007ad60`, `vtable[+0xc]` dispatches to a
      position-independent shellcode in SRAM, which copies the Zephyr image
      to the inactive slot, patches both `Pp` copies and requests reset.
      Active A and B both pass; `--fail-read` resets without writing a slot
      sector or `Pp`. See
      [experiments/2026-11-30-decompressor-overflow](experiments/2026-11-30-decompressor-overflow/README.md) §4.8.
- [x] Live RAM-handoff probe (2026-12-01): **the D6 hijack does not execute
      on the live band.** A `SHELL_DELAY=0x30000000` spin at the first
      shellcode instruction does not shift the reset (1.12 s), so control
      never reaches `BSS_SHELL`; a calibrated `0x05`-reboot oracle gives
      3.08 s, and a 4-block control answers `10 d6 01` without any
      advertisement. Plain over-reads return `10 d6 01` up to 80 KiB but
      reset from 96 KiB on, so a fatal live structure sits at
      `0x20028f70..0x2002cf70` (inside the heap). The read therefore kills
      the band before `0x54d40` returns to the `*RES_PTR` reload. The
      dispatch chain (`0x526c8` -> `0xe7ad6` -> `vtable[0xc]`) is correct.
      A working D6 hijack needs a new primitive; see
      [AUDIT §U](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] D6 over-read ruled out (2026-12-01, offline): the block read is
      `0x52708(dev, fp, malloc(0x1400), csz)` and the probe files declare
      `csz = L`, so the §U3 table is one contiguous `L`-byte write into `buf`.
      The fatal object is not a boot task stack (all 19 stacks end below
      `0x20014f68`), not static (the range is zero at boot and has no code
      references), not a constant-size allocation (only three sites `>= 0xb50`
      image-wide, none in the DFU path), and not the D2 timer (`0xa00` is its
      period, not a stack). The remaining candidate is the BT-core region just
      below the CMAC image at `0x20035400`. Either way `*0x2007ad60` is above
      the wall and every write starts at `buf`, so this primitive cannot
      deliver a handoff, independent of `delta`. Next surface: the boot-time
      resource parser (section 8 is writable block-by-block via D6). See
      [AUDIT §V](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **BLE app-protocol overflow found (2026-12-02, offline):** the primary
      app service's GATT write dispatcher (`0x18b5e`) calls `0x86b8`, whose
      command 4/6/10 branch (`0x883a`) does
      `memcpy(0x200540d5 + cur, data + 1, len - 1)` with **no bound check**
      (the sibling branches 11/12 parse a declared-length header first).
      `cur` is a `u16` in `.bss` at `0x200540b2`, so the append is continuous
      and wraps at 64 KiB. The buffer is exactly 270 bytes; offset 270 is the
      busy flag and offset 271 is `[0x200541e4]`. Command 4 is in the
      unauthenticated whitelist and is accepted on every gate branch, so no
      handshake is needed. This is above the §V wall, needs no flash write and
      no CMAC. See
      [AUDIT §W](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **Arbitrary write is cmd 17, not cmd 25 (2026-12-02, offline):** cmd
      25/26 are gated by the NFC-present byte `0x2005beb5` (0 at boot; set
      only by `0x7596c` from an HCI/NFC query), and emulation confirms they
      return `0xff` without reaching `0x85d0`. cmd 16/17 call `0x8354`, which
      appends into `[0x200541e8] + 2 + cur` with bound `cur+len < 0x16e` and
      **no NFC gate**. Pointing `[0x200541e8]` at a structurally-zero `u16`
      (`P = pxReadyTasksLists[4].count + 1 = 0x20003f0d`, since the count is
      32-bit) gives a 5-byte write at `0x20003f0f`.
- [x] **Ready-list hijack modelled and PoC-passing (2026-12-02, offline):**
      `pxReadyTasksLists` is static at `0x20003ebc` (stride 20). The
      priority-4 list is already the highest ready bit, so neither
      `uxTopReadyPriority` nor `pxCurrentTCB` is touched and the stack-canary
      check still sees a real TCB. The 5-byte write sets
      `list[4].pxIndex` to a fake item staged in the overflow window, leaves
      `list[2]`/`list[3]` byte-identical (verified), and only bumps
      `list[4].count`'s middle bytes; the fake
      item's owner is a fake TCB whose `pxTopOfStack` points at a fake stack
      with `lr = shellcode`. `ble_app_target.py` runs the real `0x86b8`,
      `0x8354` and `0xde220` under Unicorn and verifies
      `pxCurrentTCB = 0x20054220`, `pxTopOfStack = 0x20054240`,
      `lr = 0x20054311`. Still requires a live handshake (cmd 17 is
      post-auth) and a benign reachability probe before any full run.
- [x] **GATT map listed read-only (2026-12-02):** connected, discovered
      attributes, disconnected; no value reads and no writes. The app service
      is `0xFEE0` (handle `0x002d`). The write dispatcher's first special case
      is `[ctx+0x58]` → `0x86b8`. Rebuilding the service registration
      (`0x18dac`) reproduces every discovered handle (14/14) and the computed
      end handle `0x66`, which fixes the target offline: `[ctx+0x58]` holds the
      **value handle `0x59`** of characteristic
      `00000011-…-0009af100700` (declaration `0x58`, CCCD `0x5a`). The other
      branches are `0x5c` → `0x161dc`, `0x62` → `0x519ac` (auth, char `0x0016`),
      `0x65` → `0x51948` (chunked, char `0x0017`). BlueZ reports the declaration
      handle, which is why the enumeration shows `0x58`. Default MTU is 23
      (≤19 payload bytes per write), which is fine because both the cmd-4 stage
      and the cmd-17 write append by `cur`. See
      [AUDIT §W14](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **Live mini-probe run (2026-12-02):** one 1-byte pre-auth `cmd 3`
      and one validated 5-byte `cmd 16` were written to handle `0x59`
      (no overflow, no heap overflow, no flash). `btmon` shows both
      `Write Commands` in the air and the CCCD `0x005a` `01 00` write
      answered; the link is encrypted (AES-CCM, LE SC); the working
      chunked/auth notifications on `0x0065` prove the notify stack.
      Offline, the real `0x86b8` with `cmd 3` calls `0x19d4c(…, 0x5a, 0x59)`,
      and `0x19d4c` is the sole path to the sender and is itself live.
      Therefore the silence is **not** the notify path: the write
      dispatcher `0x18b5e` never entered `0x86b8` because its gate
      `0x1a654` returned 0. That gate is `hw_gpio_get_pin_status(0, 25)`:
      `0x50020a00` is the DA1469x GPIO block (data per port at `+0`,
      set at `+8`, reset at `+0x10`, `P<p>_<n>_MODE_REG` at
      `0x18 + 4*(pin + 32*port)`), so the gate is the **level of pin
      P0_25**, a hardware line — the firmware even drives it low itself
      (`0x1009c(25, 0)` at `0x10d3c`). Band healthy afterwards (battery
      90%, serial unchanged).
      See [AUDIT §W15–W17](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [ ] **PIVOT — `0x0011` is hardware-gated; target `0x0016/0x0017`.** The
      `cmd 4 → cmd 17 → cmd 1` chain is unreachable on this band: its gate
      is the level of GPIO `P0_25`, not any BLE-visible state (link
      encryption is ruled out: the link is encrypted). The live channel is
      the Huami-2021 pair (`0x519ac` write-handler, `0x51948`/`0x50ce0`
      read path), which is already proven live by the auth notifications.
      Next: audit frame parsing in `0x51ee8` / `0x524ec` for a
      length/bounds primitive reachable over `0x0016`.
- [x] **Wake-gate hypothesis tested and closed (2026-12-02).** Owner
      approved one more benign probe: 38 one-byte pre-auth `cmd 3` writes
      over 75 s with the band's screen kept awake, CCCD subscribed, auth
      done, link stable. Zero notifications. So the `P0_25` gate is not
      "band awake / display on"; the line stays low (or belongs to a node
      that BLE cannot raise). See
      [AUDIT §W16](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **2021 frame parser audited (offline).** `0x51ee8` reads through a
      bounds-checked reader (`0x52190` init, `0x521ae` remaining,
      `0x521d0`/`0x521f0`/`0x5221a`/`0x5223e`/`0x52264` all refuse when
      `remaining` is short), uses the real ATT length, and zeroes its
      32-byte output struct first. No overflow in the parser itself; open
      targets are `0x52040` (response build), `0x50ce0`/`0x50d64`
      (queue/handler `0x50e88`) and the type-3 branch `0x51a24..`.
      See [AUDIT §W18](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **Гейт `0x0032` открыт штатной auth — токен 0, подтверждено живьём
      (2026-12-02).** `0x132a4(v)` ищет `v` в восьми слотах `ctx+0xd8+i*0x20`;
      успешный `cmd 5` (`0x12dec`) сам пишет слот на `0x12f40` и кладёт туда
      `token = value` кадра. `--auth new` шлёт `value=0`, а `bt.log` от
      2026-12-01 (тот же `32093/40834829`) фиксирует `10 05 01`. Значит
      после auth endpoint `0x0032` доступен с `value=0`; отдельный
      «per-token key» добывать не нужно — это и есть `authkey.txt`.
      Офлайн: при слотах `-1` кадр `03 07 00 03 00 01 00 00 00 32 00 01`
      отвергается, при `token=0` доходит до `0x516e0(len=2, {02 01})`.
      **Живьём** (разрешение владельца): auth + этот один кадр → браслет
      прислал `03 03 00 0e 00 02 00 00 00 32 00 02 01`, то есть тело
      `02 01`. Гейт открыт, pre-auth не нужен.
      **Транспорт проверен живьём** (`--stage rehearse`): 67 фреймов /
      994 байта subcmd 1 → `32 00 02 01`; subcmd 7 `count=1` →
      `32 00 08 01`.
      **Живой code-exec получен (2026-12-02).** `--stage exec`:
      переполнение `0x32`/subcmd 7 (`count=162`) восстановило `CH`,
      подменило `CH+0x120` на фейковую таблицу в `BUF` (`[0]` =
      шеллкод, `[4]=0x132e5`); триггер `value=0` выполнил `blx`, а
      проба `value=0x41` получила `02 01` — токен `0x41` в слоте 1
      появился только из шеллкода. Без DFU, flash и stock-слота.
      Первый запуск оборвал связь из-за `[4]=0` в фейковой таблице;
      после фикса — успех, браслет `V1.0.6.20`, 90%.
      Побочный эффект: спан обнуляет девятую запись таблицы команд
      (`0x0082`, 2021-auth) и ставит `CH+0x104=8`, поэтому после
      успешного прогона auth мертва до перезагрузки (AUDIT §AC).
      **Но auth и не нужна:** токены сессии пережили disconnect, гейт
      `0x0032` открыт без auth (`value=0` и `0x41` → `02 01`), и
      повторный `exec --no-auth` прошёл целиком. DFU-reboot `0x05` и
      зарядка браслет не перезагрузили; итерации идут без reboot.
      Отчёт: `experiments/2026-12-02-live-2021-code-exec/README.md`.
      See [AUDIT §Z5, §AA, §AB, §AC](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
- [x] **Живое read-only чтение QSPI (2026-12-02).** Шеллкод `dump_shell.bin`
      (490 байт) ставится тем же span'ом и читает uncached alias
      `0x36000000+addr`; ответ — `M6D1`+addr+данные через `0x516e0`,
      CRC-режим `M6V`, restore `M6S`. В flash ничего не писалось.
      Прочитаны `Pp` (обе копии, CRC `0xE9AD` OK): `active = update =
      0x400000`, `burstcmda = 0xA82000EB`, `burstcmdb = 0x66`,
      config `31 02 07`. Значит **активен и является стоком слот B**, а
      слот A (`0x2000`) содержит `.res`-поток, не образ. CRC-32 всего
      образа в B (`0x231644`) = `0x60A76F66` = CRC официального
      `PANGU_L_1.0.6.20.fw`. Хвост слота B (`0x632000..0x6B8CC6`) —
      остаток прошлого `.res`-стейджинга (ровно `PANGU_L_59.res` с того же
      смещения), CMAC-блоба там нет. После `M6S` гейт снова OPEN, preflight
      `ready`. Отчёт:
      [`experiments/2026-12-02-qspi-read/README.md`](experiments/2026-12-02-qspi-read/README.md),
      см. [AUDIT §AD](experiments/2026-11-30-decompressor-overflow/AUDIT.md).
      Правки stage-1: `stage1_resolve_slots()` (stock = active слот),
      сохранение burst/config в `stage1_pp_write()`, отказ создавать `Pp`
      с нуля; 12 сценариев / 78 проверок PASS, включая fail-safe:
      без подтверждённой записи счётчика прыжка в custom нет.
- [x] **Read-only stage-1 test image (2026-12-02):** `MODE=stage1 WRAP=1`
      собирает base-0 `Qq` (49 520 байт, payload crc32 `0xA1444846`,
      entry `0x2665`) с `stage1_resolve_slots()` и HAL, который отказывает
      в `program`/`erase`. Хостовый тест (6 сценариев) сравнивает весь
      RAM-образ до/после `report`, `install` и `commit` — ни одного
      изменённого байта; `commit` возвращает `NO_BACKUP`.
      `stage1_diag_write_capable() == 0`, `stage1_diag_arm(1) == -1`.
      `check-boot` PASS. Через DFU образ не прошивался (нет подписи
      Huami); позже, 2026-12-02, G2 записал его в слот A через RAM-оболочку
      (см. ниже). Отчёт:
      `experiments/2026-12-02-stage1-image/README.md`.
- [x] **Manual-mode QSPI write driver (2026-12-02, offline):** portable
      HAL (`qspi_hal.c`) с `0x06/0x05/0x34/0x21`, стиранием 4 КБ,
      страничной записью и 4-байтовой адресацией; модель QSPIC+NOR на
      хосте (107 проверок PASS), включая тайминги, ожидание готовности
      перед `WREN` и stage-1 end-to-end
      `install → 3 попытки → rollback` (68 program / 8 erase, ноль ошибок,
      сток не изменён). Board glue `qspi_hal_board.c` компилируется под
      Cortex-M33, все функции HAL в `.ramfunc`. Отчёт:
      `experiments/2026-12-02-qspi-write/README.md`.
- [x] **Write-capable stage-1 build behind two interlocks (2026-12-02,
      offline):** `MODE=stage1 STAGE1_WRITE=1` линкует HAL в
      диагностический образ, но запись остаётся запрещённой, пока не
      вызван `stage1_diag_arm(1)`; `main()` этого не делает. Хостовый тест
      `stage1_write_test.c` — 38 проверок PASS: disarmed install ничего не
      меняет, armed install пишет только `Pp.update`, disarm блокирует
      счётчик, armed-загрузки 1→2→3 откатываются, стоковый слот побайтно
      не изменён. Write-образ `check-boot` PASS (51 732 байта, payload
      crc32 `0xA471B892`, sha256 файла `a05d8d45…`), все функции HAL и
      обёртки записи в `.ramfunc`
      (`0x20000200..0x20000ae0`). Образ собран, но не прошивался. Отчёт:
      `experiments/2026-12-02-qspi-write/README.md`.
- [x] **IRQ/vector-table audit + RAM critical section (2026-12-02,
      offline):** в write-образе IVT и обработчики были во flash,
      `VTOR=0`, `PRIMASK` не закрывает NMI/HardFault → fault в окне дал
      бы lockup. Добавлен `qspi_critical.c` (PRIMASK + перенос `VTOR` на
      const RAM-таблицу `qspi_ram_ivt` в `.ramfunc.ivt`, 256-aligned) и
      naked-заглушка `qspi_emergency_stub`, которая восстанавливает
      XIP/кэш/VTOR/PRIMASK и делает tail-branch в оригинальный
      обработчик. Хост-тест порядка событий — 37 проверок PASS;
      `check_ram_ivt.py` на собранном ELF — 9 проверок PASS (ни один
      entry не указывает во flash). Read-only образ побайтно не
      изменился. Отчёт:
      `experiments/2026-12-02-qspi-write/IRQ-AUDIT.md`.
- [x] **Unicorn replay of the compiled write path (2026-12-02, offline):**
      `replay_ramfunc.py` грузит реальный `.ramfunc` из write-ELF и
      исполняет под Unicorn (Cortex-M33) против модели QSPIC/NOR/SCB/CACHE.
      73 проверки PASS: program/erase дают точные команды и содержимое NOR,
      read-only `qspi_board_probe` читает JEDEC `EF 80 19`, SR1 и SR2, не
      отправляя `WREN` и ничего не программируя,
      `VTOR`/`PRIMASK`/кэш восстанавливаются, запись через границу страницы
      делится на две, и **HardFault, внедрённый внутрь окна**, проходит
      через RAM-таблицу и заглушку в flash-обработчик уже с восстановленным
      XIP. Во всех сценариях ни одна инструкция не выбрана из flash, пока
      окно открыто. Железо не трогалось. Отчёт:
      `experiments/2026-12-02-qspi-write/IRQ-AUDIT.md`.
- [x] **Timing budget of the write path (2026-12-02, offline):**
      `timing_budget.py` измеряет по настоящему `.ramfunc` стоимость
      одного статус-опроса — **63 инструкции** — и выводит из неё
      таймауты вместо оценки. При 96 МГц и минимально возможном одном
      такте на инструкцию опрос занимает 0.656 мкс; datasheet-худшие
      3 мс/400 мс требуют 4572/609524 опросов. `QSPI_READY_POLLS`
      поднят до **2 000 000** (запас 3.28× на стирание, «залипшая»
      часть возвращает ошибку за ~1.31 с). `qspi_write_enable()` теперь
      сначала ждёт `BUSY=0`, потому что занятая NOR игнорирует `WREN`;
      модель это воспроизводит (`ignored_enables`). Проверки: драйвер
      **107**, critical section **37**, write glue **38**, объектные
      **2**, Unicorn **73**, timing **6** — всего **263 PASS, 0 FAIL**.
      Отчёт: `experiments/2026-12-02-qspi-write/README.md`.
- [x] **Read-only QSPI fingerprint probe (2026-12-03, offline):**
      добавлены `qspi_read_jedec()` (`0x9F`), `qspi_probe()` (JEDEC +
      SR1 + снимок `CTRLMODE`; `CTRLBUS` на этой части write-only) и
      `qspi_board_probe()` в полном
      critical-окне. Это первый кандидат на живое упражнение manual mode
      без единой записи: нет `WREN`, erase или program, флеш не меняется.
      Хостовый тест — 24 новые проверки (включая `BUSY`/`WEL`/BP и
      неизменность флеша), Unicorn-реплей — 17 новых проверок реального
      `.ramfunc` (JEDEC, возврат `AUTO_MD`, VTOR, PRIMASK, flush, ноль
      flash-выборок в окне). `check_ram_ivt.py` — 9 PASS. В `LIVE-PLAN.md`
      оформлен как **G0b**; живой прогон — ниже.
- [x] **G0b: живой read-only QSPI probe (2026-12-03, live):** с
      отдельного разрешения владельца поставлена self-contained оболочка
      `qspi_probe_shell.bin` (346 Б, sha256 `2a5ea0ea…`) через тот же
      overflow-хук. Она снимает `AUTO`, читает `0x9F`/`0x05`/`0x35`,
      снимает `CTRLMODE` и возвращает режим; `WREN`, erase и program не
      вызываются, флеш и `Pp` не меняются, перезагрузки нет. Результат —
      **PASS, 0 problems**: JEDEC `EF 80 19` (**Winbond W25Q256JW,
      32 МиБ, 1.8 В**), SR1 `0x00` (не busy, WEL=0), SR2 `0x02` (QE),
      `CTRLMODE 0x25B3 -> 0x25BE -> 0x25B3` (AUTO снят, биты `0x3C`
      выставлены, режим восстановлен побайтно). Реальная vtable
      восстановлена, gate отвечает `02 01`. Побочный вывод: `CTRLBUS`
      (`+0x00`) на этом QSPIC **write-only**, читать его для диагностики
      нельзя; сток тоже не читает. Офлайн-тест оболочки —
      `test_qspi_probe_shell.py` (**39 PASS**), живой запуск —
      `qspi_probe_live.py`. Отчёт:
      `experiments/2026-12-02-qspi-read/qspi-probe-report.md`.
- [x] **Live read-only SRAM / QSPIC context dump (2026-12-03):** с
      разрешения владельца поставлен тот же overflow-хук, но с
      `ram_shell.bin` (читает абсолютный адрес SRAM). Снято
      `0x20004AE8..0x20004BE8` (256 Б, `qspic-ctx-2026-12-03.bin`) и
      `0x20000000..0x20000800` (2 КБ, `ram-low-2026-12-03.bin`), vtable
      восстановлен (`02 01`). Найдено: QSPIC-дескриптор требует
      `+0x12=1`, `+0x10=1`, то есть **ровно `0xFF 0xFF`**; `0x20000644`
      — отправитель `0xFF`; стоковый вход ставит `CTRLBUS=1` и
      `CTRLMODE |= 0x3C` (IO2/IO3 OEN+DAT), а выход — `CTRLBUS=4`,
      `CTRLMODE &= ~0x0C`, затем AUTO. **Исправлен реальный баг HAL:**
      без `0x3C`/quad-выхода IO2/IO3 висели бы в окне, а XIP мог не
      подняться после него. Тот же дескриптор дал точные команды записи:
      `+0x20=0x21` (erase), `+0x23=0x34` (quad page program), `+0x24=0x02`;
      `+0x16=0` выбирает ветку с `0x34`, и сток шлёт `0x34` + 4-байтовый
      адрес с переходом данных на четыре линии. **Драйвер переведён с
      непроверенной `0x12` на стоковую `0x34`.** `test_qspic_ctx.py` —
      **17 PASS**; Unicorn-реплей +3 проверки (первый CS в режиме
      `0x3C`, quad-фаза данных, после выхода `0x31`). Отчёт:
      `experiments/2026-12-02-qspi-read/README.md`.
- [x] **Compiled probe wired into stage-1 diagnostics (2026-12-03,
      offline):** добавлен `qspi_read_status2()` (`0x35`), поле `status2` в
      `struct qspi_probe_result` и read-only обёртка
      `stage1_diag_qspi_probe()` под `MIBAND6_STAGE1_WRITE`; взвод ей не
      нужен, потому что она не может писать. Хостовый драйвер — **107
      PASS** (SR2, `BUSY`/`WEL`/BP, живой `CTRLMODE 0x25B3`), stage-1 glue
      — **38 PASS**. Unicorn-реплей теперь загружает и `text`, и
      `.ramfunc`, и вызывает реальную обёртку: JEDEC `EF 80 19`, SR1
      `0x00`, SR2 `0x02`, `CTRLMODE 0x25B3 -> 0x25BE -> 0x25B3`, поток
      команд `FF 9F 05 35`, ноль `WREN`/program/erase, VTOR/PRIMASK/кэш
      восстановлены, ни одной выборки из flash в окне. Итог: драйвер
      **107**, critical **37**, write glue **38**, объектные **2**,
      Unicorn **73**, timing **6** — **263 PASS, 0 FAIL**. Пересобраны
      `stage1-write-failsafe.fw` (51 732 байта, sha256 `a05d8d45…`,
      payload CRC32 `0xA471B892`) и `stage1-boot.fw` (52 752 байта,
      sha256 `22691960…`, payload CRC32 `0xD3730A5E`); chainload
      `build.sh` — **262 PASS**. Ничего не прошивалось и не загружалось;
      браслет не трогали. Отчёт:
      `experiments/2026-12-02-qspi-write/README.md`.
- [ ] **Live-write plan (draft, NOT executed):**
      `experiments/2026-12-02-qspi-write/LIVE-PLAN.md` — инварианты
      (сток не трогать, `Pp` не писать до proven-драйвера, первый
      контакт — один сектор в слоте A с read-back), ворота G0..G4 с
      отдельным разрешением владельца на каждое, критерии немедленной
      отмены. Девкита и запасного браслета нет; живая запись запрещена
      без явного «да» на каждом шаге.
- [x] **G0 safe-read preparation (2026-12-02, offline):**
      `experiments/2026-12-02-qspi-read/g0_read.py` — read-only сверка
      живого состояния через доказанный alias-примитив: `Pp` обе копии
      побайтно + разбор, головы слотов A/B, CRC32 стока на устройстве
      (`0x60A76F66`), якоря хвоста против дампа и `PANGU_L_59.res`,
      восстановление vtable. Без записи во flash, без manual mode, без
      JEDEC. `g0_offline_test.py` — 26 проверок ожиданий PASS. Запуск
      только после разрешения владельца; dry run ничего не шлёт.
- [x] **G0 executed on the live band (2026-12-02):** владелец дал
      разрешение; прогон `g0_read.py --execute --i-understand-ram-write
      --no-auth` — **16 проверок PASS, 0 проблем**. `Pp` обе копии
      совпали с эталоном (CRC16 `0xE9AD`, active=update=`0x400000`,
      burstA `0xA82000EB`, burstB `0x66`), слот A — `NERES;` (на момент
      G0; позже G2 записал туда образ), слот B —
      `Qq`, CRC32 стока `0x60A76F66`, все якоря хвоста и срез `.res`
      совпали, настоящая vtable восстановлена (`02 01`). Записей во
      flash не было. Свежий ECDH-auth вернул `unexpected auth response:
      None` (браслет проигнорировал запрос), сработал сохранённый токен
      `0x0032`; это зафиксировано в README. Отчёт:
      `experiments/2026-12-02-qspi-read/g0-report.md`.
- [x] **G1 executed on the live band (2026-12-02):** первая живая запись
      во flash, только сектор `0x002FE000` слота A. Write- и erase-путь
      выполнен **стоковыми обёртками апдейтера** `0xd19f0`/`0xd1a22`
      (не собственным непроверенным драйвером). Перед записью RAM-рутины
      сняты дампом (`g1-ram.bin`, 3072 Б) и дизассемблированы
      (`g1-ram.asm`): подтверждены `PRIMASK`, снятие `AUTO_MD`, выбор
      команды из живой таблицы устройства, возврат auto mode. Результат:
      erase → `FF`, 16 байт `4731a55ac33c99660ff012ed7ee78118` записаны
      по одному байту и прочитаны обратно, повторный erase → `FF`,
      vtable восстановлена. Стоковый слот B, `Pp` и голова слота A не
      тронуты; финальный G0 — 16/16 PASS, CRC32 стока `0x60A76F66`.
      Найдены и исправлены две безопасные ошибки протокола (7-байтовый
      `E`, многофреймовый `P`). Отчёт:
      `experiments/2026-12-02-qspi-read/G1-REPORT.md`.
- [x] **G2 executed on the live band (2026-12-02):** весь
      **read-only** образ `stage1-readonly.fw` (49 520 Б) записан в
      неактивный слот A. Канал отдаёт только первый 9-байтовый фрейм,
      поэтому [`bulk_shell.S`](experiments/2026-12-02-qspi-read/bulk_shell.S)
      держит курсор в SRAM и пишет по 8 байт за запрос; окно жёстко
      зашито `0x2000..0xE170`. Перед записью снята копия области
      (`g2-slotA-before.bin`, sha256 `17c45bce…`). 13 секторов: erase →
      проверка `FF` → 512 блоков по 8 байт → read-back всего сектора;
      несовпадение — повтор до трёх раз. Полный образ совпал с `.fw`
      (sha256 `67ec7dc612009442…`), vtable восстановлена. `Pp` и слот B
      не тронуты; контрольный G0 — **17/17 PASS**, `Pp` CRC16 `0xE9AD`,
      CRC32 стока `0x60A76F66`, хвост слота B совпал. Оффлайн:
      `test_g2_sim.py` воспроизводит все 6190 запросов и даёт образ байт
      в байт. G3/G4 (`Pp.update`/`Pp.active` = A) **не делались** — нужен
      загрузочный образ с проверенным QSPI-HAL и копия CMAC. Отчёт:
      `experiments/2026-12-02-qspi-read/G2-REPORT.md`.
- [x] **G2b: fail-safe образ перезаписан в слот A (2026-12-02):** повтор
      G2 с новой сборкой `stage1-readonly-failsafe.fw` (49 552 Б, payload
      CRC32 `0xC7ABED2A`, sha256 `d54617a4…`). Окно оболочки расширено до
      `0x2000..0xE190`, это 13 секторов и 6194 блока по 8 байт. Перед
      записью снята live-копия `g2-b-slotA-before.bin`
      (sha256 `d2dac936…`), она побайтово равна предыдущему G2-образу плюс
      32 байта `FF`. Все 13 секторов стёрты, записаны и проверены;
      полный read-back совпал с `.fw` (sha256 `d54617a4…`), vtable
      восстановлена. `Pp` и слот B не тронуты; контрольный G0 —
      **17/17 PASS**, `Pp` CRC16 `0xE9AD`, CRC32 стока `0x60A76F66`.
      Оффлайн: `test_shells.py` — 60 проверок, `test_g2_sim.py` —
      симуляция всех 6194 запросов, байт в байт. Отчёт:
      `experiments/2026-12-02-qspi-read/G2B-REPORT.md`.
- [x] **G2c: chainloader stage-1 записан в неактивный слот A (2026-12-03,
      live flash write):** `slot_write.py` записал `stage1-boot.fw`
      (52 752 Б, sha256 `22691960…`) в окно `0x2000..0xEE10` — 13
      секторов, 6594 блока по 8 байт. Оболочка — тот же `bulk_shell.S`,
      собранный с `--defsym IMG_SIZE=52752` (`bulk_shell_boot.bin`);
      сборка по умолчанию побайтно совпала со старым `bulk_shell.bin`.
      Перед записью снята live-копия окна
      `slot-boot-slotA-before.bin` (sha256 `1e3dda25…`): это прежний
      fail-safe образ плюс 1200 байт `FF`. Все секторы стёрты в `FF`,
      записаны и прочитаны; полный read-back совпал с `.fw`
      (sha256 `22691960…`). `Pp` (обе копии, CRC16 `0xE9AD`,
      active=update=`0x400000`), слот B и CRC32 стока `0x60A76F66` не
      менялись; vtable восстановлена. Независимый read-only `verify` и
      контрольный G0 — **17/17 PASS**. ОС по `+0x20000` и секторы
      счётчика не писались, ребута не было, образ не загружался.
      Оффлайн: `test_bulk_boot.py` пишет образ в модель слота A и
      проверяет границу `0xEE10`, `Pp` и слот B. Отчёт:
      `experiments/2026-12-02-qspi-read/G2C-REPORT.md`.
      **G3 (`Pp.update = A`) не делался:** по проектной трактовке booter
      входит в upgrade-слот при `active != update` (живьём не
      проверено), поэтому следующий reset мог бы войти в непроверенный
      stage-1; это необратимый шаг без вскрытия, если stage-1 не
      поднимет BLE.
- [x] **Stage-1 chainloader boot image (2026-12-02, offline):** собран
      настоящий загрузочный stage-1 (`MODE=stage1-boot`), который ROM
      входит из кастомного слота. Контракт: stage-1 занимает
      `custom+0x00000..0x1FFFF`, ОС — `Qq` по `custom+0x20000` (payload
      `+0x400`), ОС линкуется в alias `0x16022400`; stage-1 проверяет
      `Qq`/размер/CRC32/SP/Thumb-reset, находит factory-CMAC в стоке,
      считает попытку, копирует `0x16618` байт блоба в `0x20035400` и
      передаёт handoff в `r0`. ОС обязана обнулить A/B-счётчик после
      успешного старта. Хостовый тест — **64 проверки PASS** на 32-МиБ
      модели; Unicorn-тест реального трамплина — **16 PASS** (VTOR, MSP,
      PRIMASK, MPU/SysTick off, handoff). Полный оффлайн-путь
      (`test_full_boot.py`): C-ОС, слинкованная в `0x16022400`, получает
      handoff, поднимает factory-CMAC реальным `cmac_boot()` (CMI
      code/data/shared/end, флаг параметров, шесть калибровок
      `0x07/0x40..0x44` из настоящего NVMS-мапа раздела 2, TRNG seed),
      публикует две
      очереди CMI и флаг записи `0x11` (`cmac_post_boot`, стоковые
      `0xdf544`/`0xdf5a4`) и только затем сбрасывает A/B-счётчик через
      `stage1_os_mark_healthy` — **78 проверок PASS**. Отдельные сценарии
      «CMI завис»: `cmac_boot` = `-2`, счётчик не обнуляется, маркер
      неудачи — образ не объявляется здоровым; флаг `0x07` не ноль →
      fallback `0x32`; стёртый раздел → дефолты; стёртая `0x11` → нет
      `flag_notify`. `slot_image.py` собирает и проверяет слот A целиком
      (stage-1 + ОС + стёртые счётчики), **12 проверок PASS**.
      NVMS-ридер: таблица `0x217b94` (`id/len/offset`), 9 записей,
      **84 проверки PASS**, сверка карты с payload — **16 PASS**,
      сверка со стоковыми `e86e8`/`e8680`/`df3fc` под Unicorn — **44 PASS**;
      проверки реального дампа — **12 PASS**.
      Весь `build.sh` — **619 PASS, 0 FAIL**.
      Образ: 52 752 байта, payload
      CRC32 `0xD3730A5E`, entry `0x2A51`, sha256 `22691960…`, CMAC-тесты
      `0xdf3fc`/`0xe5eb0` — **66 PASS**.
      `check-boot` PASS, `check_ram_ivt.py` PASS. **Не записывался и не
      загружался**; живой QSPI HAL и реальная ОС всё ещё нужны. Отчёт:
      `experiments/2026-12-02-stage1-chainload/README.md`.
- [x] **H:4-транспорт, BLE bring-up и advertising (2026-12-03, offline):** разбор
      CMAC TX-пути `0x1d86` показал, что направления асимметричны:
      host→CMAC идёт вендорным кадром `05|a0|a1|a2|len|payload`, а
      CMAC→host — обычным H:4-потоком (`04 event`, `02 ACL`), потому что
      CMAC сам добавляет тип и HCI-заголовок. Модель `cmi_model.py`
      исправлена (`pack_h4_event`/`pack_h4_acl`/`split_h4`), драйвер
      `cmac_cmi.c` получил `cmi_stream_t` с разбором по типу и длине
      заголовка и корректным заворотом кольца на 504 байтах.
      `ble_hci.c` реализует `IDLE → WAIT_RESET → WAIT_VERSION →
      WAIT_ADDR → READY`: `0x0C03` Reset, `0x1001` Read Local Version,
      `0x1405` Read BD_ADDR; чужие opcode игнорируются, ошибочный статус,
      неизвестный тип и таймаут переводят в `ERROR`.
      Дальше `ble_hci_advertise()` включает legacy advertising
      стандартными LE-командами: `0x2001` маска `0x1f`, `0x2005`
      random address из BD_ADDR, `0x2006` параметры (16 байт, как сток),
      `0x2008` данные, `0x2009` scan response, `0x200A` enable. Ответы
      CMAC разбираются как H:4 LE Meta: `0x01` Connection Complete и
      `0x02` Advertising Report (адрес, данные, RSSI); успешное
      подключение переводит в `CONNECTED`. Таблица `0x14680` из 18
      записей — не полный набор команд: сток шлёт `0x2006/0x2008/0x2009/
      0x200A`, которых в ней нет, поэтому стандартные команды идут общим
      путём. Хостовый тест — **147 PASS**, включая динамического пира,
      точные байты всех шести advertising-команд и LE Meta. Модуль
      подключён к `os_main()`: C2S-кольцо инициализируется до
      `cmac_boot()`, образ объявляется здоровым только после
      `ADVERTISING`; полный Unicorn-путь — **78 PASS**, при мёртвом CMAC
      BLE остаётся в `IDLE` и счётчик не сбрасывается. Живого прогона не
      было.
- [x] **`--diag-cmi` снял транспорт CMAC (2026-12-03, live):** после
      RAM-прогона ОС retained-страница `0x2007F000` подтвердила
      warm-детект (`0x6C = "WARM"`, code/data/shared
      `0x35400/0x4B908/0x50800`), привязку PDC (`0x50444301`, entry 1) и
      снятие `RESYNC` (`flags=0`, `signals=1`). Главное: C2S-кольцо
      `wr == rd == 0x20`, приватные счётчики CMAC тоже `0x20/0x20` — это
      ровно два кадра, `LE Set Event Mask` (17 Б) и
      `LE Set Random Address` (15 Б), то есть **CMAC забрал обе
      команды**. S2C вырос ровно на 4 байта (единственный вендорный
      статус `04 10 01 00`), на вторую команду ответа нет; ОС осталась в
      `WAIT_RANDOM_ADDR`, health-gate `0xDEADBEEF`. Значит ошибка не в
      приёме/кольце/PDC, а в диспетчере/пути ответа после первой
      команды; оба опкода в образе есть (`0x2001→0x135bd`,
      `0x2005→0x13b5d`, таблица `0x13444`), а обработчик `0x2005` на
      любом пути шлёт статус через `0xb0cc`. Диспетчер `0x4254` при
      отсутствии опкода в `0x13444` возвращает 0 **молча** — это и
      объясняет отсутствие события. Следующий дискриминатор: послать
      `0x2005` первой командой (ответ есть → потерян повторный wake;
      нет → RX-путь/очередь или диспетчер). См.
      [CMAC README §5.4–5.5](experiments/2026-11-28-cmac/README.md).
- [x] **RX-путь CMAC: в `0x4254` уходит `a2` (2026-12-03, офлайн):**
      внутренний узел (магия `0x8338`) снимается `0x95b8`; ключ
      `node+8` = `a0` (`0x0805`) выбирает `0x4254` в таблице `0x15fb4`,
      `r3 = node+0xc` = `a2` (HCI-опкод), `r1 = node+0x10` = payload.
      Обработчик `0x2005` (`0x13b5c`) сам использует `r3` как опкод в
      статусе `0xb0cc`, поэтому поле подтверждено и со стороны
      получателя. Кандидат «неверное поле опкода» исключён: второй
      кадр либо не становится отдельным узлом, либо узел не
      диспетчеризуется. Следующий снимок — голова очереди `0x20002cc0`
      и объект парсера `0x2000320c`. См.
      [CMAC README §5.6](experiments/2026-11-28-cmac/README.md).
- [x] **Host→CMAC — H:4, вендорный кадр только внутри CMAC (2026-12-03,
      офлайн):** парсер приёма `0x995c` (объект `0x2000320c`) разобран
      целиком: состояние 3 ищет `01 03 0c 00`, состояние 0 читает байт
      канала (`0x01` команда / `0x02` ACL), затем заголовок, сверяет
      длину по таблице `0x1597c` и вызывает `0x1c04` (команда) или
      `0x1b62` (ACL). Значит в кольцо пишется обычный H:4, а
      `05|a0|a1|a2|len|payload` — внутренняя очередь CMAC
      (`0x95b8` → `0x4254`). Это объясняет `wr == rd == 0x20`: оба
      вендорных кадра начинались с `0x05`, парсер уходил в resync и
      выбрасывал байты; событие `04 10 01 00` — Hardware Error, а не
      Command Complete. Добавлены `cmi_pack_h4_cmd()` и сборка
      `BLE_HCI_TX_H4`; офлайн-тест `test_h4_tx.py` показывает, что в
      C2S первыми уходят `01 03 0c 00` и `01 01 10 00`, образ доходит
      до `ADVERTISING`. Обе сборки (офлайн и живая) компилируются с
      `-fno-if-conversion -fno-if-conversion2`: Unicorn 2.1.4 путает
      ITSTATE и иначе отвергает следующий `B.W`. ACL для GATT-уведомлений
      пока остаётся вендорным — нужен `cmi_pack_h4_acl()`. См.
      [CMAC README §5.7](experiments/2026-11-28-cmac/README.md).
- [ ] **Ключ приложения устарел; RAM-путь держится на токене Zepp Life
      (2026-12-03):** после RAM-прогона браслет отверг сохранённый ключ
      и с хоста, и из Mi Fitness (`10 05 25`, `10 83 07`,
      `AUTH errorCode=1`). Повторный пейринг через Zepp Life создал новое
      спаривание; ключ, которым теперь пользуется приложение, нам
      неизвестен, поэтому `authkey.txt` исторический. `rd.install` всё
      равно прошёл: успешная auth Zepp Life записывает `token=0` в слот
      `0x132a4`, и токен переживает disconnect, пока браслет не
      перезагрузится. DFU и собственная auth закрыты до извлечения
      нового ключа; без нужды не перезагружать и не переспаривать
      браслет — это сотрёт retained-маркеры и токен.
- [x] **Сканирование, extended advertising и ATT/GATT (2026-12-03,
      offline):** `ble_hci.c` расширен пробой возможностей
      (`0x2003` LE Read Features + `0x2002` LE Read Buffer), legacy
      scanning (`0x200b`/`0x200c`), extended advertising
      (`0x2036/0x2037/0x2038/0x2039`) и extended scanning
      (`0x2041`/`0x2042`). Extended-процедуры гейтятся битом 12 LE
      features; отсутствие команд `0x2002`/`0x2003` не фатально —
      `caps_status` сохраняет статус, связь остаётся в `READY`.
      `cmi_le_ext_adv_report_parse()` разбирает `0x3e/0x0d`, включая
      несколько отчётов в одном событии через `next_offset`; отчёты и
      scan responses считаются раздельно. Новый `ble_att.c` реализует
      ATT-клиент и GATT-обнаружение поверх H:4 ACL: reassembly L2CAP
      по PB, MTU exchange, Find Information, Read (By Type/By Group
      Type), Write, Notification/Indication с подтверждением,
      Error Response; постраничное продолжение при заполненном MTU.
      Отправка host→CMAC использует класс `0x0801` (`a1=0`,
      `a2=handle`, payload = L2CAP PDU) — единственная недоказанная
      деталь, изолированная в `acl_send()` и выведенная из диспетчера
      CMAC `0x1d96`/`0x1db2`. Хостовые тесты: `ble_hci_test.c` —
      **284 PASS**, `ble_att_test.c` — **70 PASS**; весь `build.sh` —
      **619 PASS, 0 FAIL**. Живых действий не было: флеш, `Pp`, vtable
      и CMAC не трогались.
- [x] **NVMS record map (2026-12-03, offline):** восстановлена таблица
      записей `ble_platform` из прошивки: `0xe864c` → объект `0x217bdc`
      (`name` `0x2176d4`, id 2) → мап `0x217b94`, 9 записей
      `{u8 id, u8 flags, u16 len, u32 offset}`. Длины включают хвостовой
      флаг (`0x07` = 3 байта, `0x11` = 2 байта). Раздел 2 плоский
      (`0x1FFF000`, 4 КБ), поэтому `offset` складывается с базой.
      MIT-ридер `nvms_record.c` встроен в `cal_read` ОС-скелета;
      **84 проверки PASS**, полный путь — **78 PASS**. **2026-12-03:
      раздел 2 прочитан живым read-only дампом** (`0x1FFF000`, 4 КБ,
      sha256 `00462344…`): запись `0x01` — BLE-MAC `FF:F2:93:A3:A5:A3`,
      что независимо подтвердило базу и карту. Все калибровки
      `0x07/0x40..0x44` и `0x11` на этом браслете стёрты (`0xFF`), поэтому
      сток и наш ОС одинаково идут на `0x32`/дефолты без `flag_notify`;
      проверено на реальном дампе в сценарии 9. Vtable восстановлен
      (`02 01`), флеш не писался.
      Отдельный Unicorn-тест вызывает реальные стоковые `e86e8`/`e8680`/
      `df3fc` на реальном объекте `0x217bdc`/мапе `0x217b94` и
      синтетическом содержимом раздела, побайтно сверяет с MIT-ридером
      (**44 PASS**), включая отказ при ненулевом флаге.
      Отчёт: `experiments/2026-12-03-nvms/README.md`; готовая read-only
      команда — `experiments/2026-12-03-nvms/PLAN-LIVE-READ.md`.
- [x] **Stage-1 fail-safe decision (2026-12-02, offline):** в
      `stage1_boot_decide()` попытка теперь обязана быть подтверждена
      записью и read-back счётчика. Если bump не удался, загрузчик не
      возвращает `BOOT_CUSTOM`, а откатывает `Pp.update = Pp.active`
      (`ROLLBACK`), либо `ROLLBACK_RETRY`, если и это не записалось.
      Иначе падающий custom-образ зациклился бы навсегда. Исправление в C
      (`qspi_stage1.c`) и в Python-модели (`stage1_model.py`);
      `qspi_stage1_test.c` — **78 проверок**, `stage1_diag_test` — 21,
      `stage1_write_test` — 38, все PASS. Добавлена read-only проверка
      источника factory-CMAC в стоковом слоте
      (`stage1_cmac_source_check`): SP в SRAM и Thumb-reset по адресу
      `stock + 0x400 + 0x15260c`, блоб не копируется и не входит в образ.
      Новый read-only образ —
      49 552 байта, payload CRC32 `0xC7ABED2A`, sha256 `d54617a4…`
      (`stage1-readonly-failsafe.fw`); write-образ — 51 732 байта,
      payload CRC32 `0xA471B892`, RAM-таблица векторов проверена
      (`check_ram_ivt.py` PASS). Слот A перезаписан этой fail-safe
      сборкой в G2b; она read-only и не загружается. Отчёт:
      `experiments/2026-11-30-decompressor-overflow/QSPI-STAGE1.md`.
- [x] ECDSA verifier audited (2026-11-29): `r` and `s` are checked for zero
      and for `< n`, and the result point is compared correctly. There is no
      trivial forgery and no `HMFWSIGN` bypass. The linked `0x1530` service is
      a second transport for the same `D0..D6` state machine, not an older
      unsigned protocol. See
      [experiments/2026-11-29-ble-first-install](experiments/2026-11-29-ble-first-install/README.md).
- [x] Offline emulation harness (2026-11-29): `payload.bin` runs under Unicorn
      on the host, with no band involved. The module lookup (`0x525f8`) is
      executed from the real image and returns the expected tables for types
      `0`, `1`, `2`, `0x82`, `8` and `NULL` for anything else. The chunked
      transport (`0x516e0`) bounds `data_byte_index + len` against the actual
      allocation, and there is no type confusion into the firmware module. See
      [experiments/2026-11-29-offline-emulation](experiments/2026-11-29-offline-emulation/README.md).
- [x] Boot-contract check (`dfu check-boot`, 2026-11-29): a candidate `Qq`
      image is rejected unless the header and CRC32 are valid, it fits one
      `0x2FE000` slot, word 0 is a stack pointer in SRAM, word 1 is a Thumb
      reset handler inside the payload (base-0) or the QSPI window (XIP), and
      the exception vectors are Thumb addresses. Calibrated against the
      official `1.0.6.20` (`PASS`, entry `0x32d`); `WRAP=1` runs it after
      packing and fails the build on a broken image.
- [x] `Qq` image builder and version patcher (`image.py`), with CRC32 repair.
      Field layout cross-checked against Renesas `ezFlashCLI` 1.0.29 and
      against the official `1.0.6.20` header (byte-identical); see
      [docs/image-format.md](docs/image-format.md). A wrapped Zephyr binary
      (47,540 bytes with the 2026-11-29 build) passes `dfu inspect` and
      `dfu check-boot`; it cannot go through DFU without a
      Huami signature, so it is waiting on SWD (the ECDSA check has no
      protocol bypass).
- [x] `Pp` product-header builder with the vendor `W25Q256JW` flash profile
      (`dfu product-header`); output is byte-identical to `ezFlashCLI`.
      The live G0b probe confirmed the part: JEDEC `EF 80 19`
      (W25Q256JW, 32 MiB, 1.8 V).
- [x] Base-0 build (`MODE=zero`): the official firmware is linked at 0 and the
      booter remaps address zero to the active image, so a base-0 Zephyr image
      does not depend on the unknown firmware-partition offset. It builds
      (`rom_start` at 0, `z_arm_reset` at `0x2244`) and wraps to a
      47,540-byte `.fw` that passes `dfu check-boot`.
- [x] DFU module registry recovered at payload `0x194ec0`: only firmware,
      font, resources, compressed resources and watchface/UIHH are updateable;
      there is no bootloader file type. The firmware module table is at
      `0x195c38`, not `0x195c58` (that is the string block).
- [x] Flash layout recovered: the NVMS table at payload `0x217ad8` gives two
      firmware slots, `0x2000` and `0x400000`, `0x2FE000` bytes each. The
      updater reads the active address from the product header, writes the
      image to the **other** slot and patches only the update address
      (`+6`). Exposed as `miband6lab nvms`; see
      [docs/flash-layout.md](docs/flash-layout.md).
- [x] Boot chain resolved from the DA1469x datasheet (6.7.4, 6.11.2): the ROM
      only verifies an Ed25519 signature from the `Qq` security section, and
      only with Secure Boot enabled. The official header has that section
      empty, so `HMFWSIGN` is never checked at boot. See
      [docs/boot-chain.md](docs/boot-chain.md).
- [x] DFU protocol model (`dfu.py`): 2020 command framing, notifications,
      block splitting, CRC-16; 189 tests pass.
- [x] BLE client (`ble/`): sect163r2 auth, chunked framing, `D0 → D2 → D3 →
      data → D5 → D6 → D7`; dry run by default.
- [x] Both auth protocols identified (2026-11-28). Mi Band 6 exposes the
      legacy challenge on `0x0009` (service `fee1`) and the 2021 ECDH
      handshake on `0x0016`/`0x0017` (service `fee0`). Gadgetbridge uses the
      legacy path by default; the 2021 path is the opt-in "New Auth Protocol".
      `dfu auth --auth old|new|auto` tests the key without sending any DFU
      command. The earlier `0x0016` attempt used the 2020 handle base
      (`0x100`) and the two extra init messages, so it could not work; the
      2021 path now matches Gadgetbridge (`handle 1`, one public-key message).
- [x] BLE bonding unblocked (2026-11-28): the band requires SMP passkey
      confirmation; `tools/scripts/ble-agent.py` registers a BlueZ
      `DisplayYesNo` agent, after which the host is `Paired: yes / Bonded:
      yes`. Without it bluetoothd logged `No agent available for request
      type 2` and the band dropped every connection.
- [x] Factory reset did **not** clear the app-level pairing key. After the
      reset (address `F5:5C:81:92:FC:34`) both auth protocols reject the
      default key `0123456789@ABCDE` with status `0x07`. The 2021 protocol
      now returns a well-formed chunked reply, so the framing is proven; the
      key itself is still the phone's random key. See
      [experiments/2026-11-28-reset-auth](experiments/2026-11-28-reset-auth/README.md).
- [x] Live, read-only BLE check (2026-11-28): the band advertises as
      `Mi Smart Band 6` (`C9:6E:05:88:E1:97`), the DFU service `0x1530` with
      control `0x1531` and data `0x1532` is present, and the auth
      characteristics `0x0009` (legacy) and `0x0016`/`0x0017` (2021) exist.
      No write was attempted. See
      [experiments/2026-11-28-ble-scan](experiments/2026-11-28-ble-scan/README.md).
- [x] Read-only preflight (`dfu preflight`): reads battery and Device
      Information, checks for the DFU/auth characteristics and warns below
      30% (or at MTU 23 when `--mtu 23` is given). It never authenticates and
      never writes; tests cover the missing-characteristic, low-battery and
      unreadable-battery paths. First live run (2026-11-28): battery `100%`,
      hardware `V0.82.17.3`, DFU control/data and auth present, result
      `ready`.
- [x] Read-only DFU handshake on the paired band (2026-11-30): the band stops
      advertising while BlueZ or a phone holds it, so `BleakClient(address)`
      failed even though BlueZ had the device. `dfu preflight`, `dfu auth` and
      `dfu flash` now accept `--bluez-path /org/bluez/hci0/dev_...` and connect
      to the existing `Device1` object without a scan. With that path:
      preflight `ready`, battery `93%`; 2021 ECDH auth `ok` (legacy `0x07`);
      `D0` returned `status 0x01`, chunk `0x2000`; `D1` returned `status
      0x01`. No `D2/D3/D5/D6` and no flash write. `pycryptodome` is required
      for both auth paths.
- [x] D5-only staging of the full RAM artifact (2026-11-30): sent
      `stage-ram.bin` (405,001 bytes, CRC32 `0xe47fee7e`, type `0x82`) with
      `--validate-only`; progress reached 100%, `D5` returned `status=0x01`,
      `D6` was not sent. The inactive slot now holds the staging stream; the
      active slot, `Pp` and resource partition were untouched. The band still
      reports `V1.0.6.20` (battery `90%`). An official `1.0.6.20` reflash
      restores the inactive slot. **Superseded:** this 405,001-byte artifact
      targets the old `buf=0x20018f80`; the corrected 421,401-byte
      `stage-ram-any.bin` (CRC `0x7908ec10`, shift-tolerant) or
      `stage-ram-freed.bin` (CRC `0x1b5c74eb`) must replace it via D2/D3/D5
      before any D6 — otherwise D6 does the 4-byte resource-header write
      instead of the handoff.
- [x] Official global `1.0.6.20` obtained and verified: size `2,299,460`,
      MD5 `1514846d0ebf1a71bb4dd7258aa8f383`, CRC32 `0x60a76f66`,
      `HMFWSIGN` valid. Local copy:
      `/tmp/opencode/official/PANGU_L_1.0.6.20.fw`; source and hashes in
      [experiments/2026-11-28-official-fw](experiments/2026-11-28-official-fw/README.md).
- [x] **Authenticated DFU reflash of the official image over BLE
      (2026-11-28).** 2021 ECDH auth with the Mi Fitness pairing key
      `<redacted>…`, session key derived, `D0` → chunk size `0x2000`, image sent
      at MTU 23 (packet 20 B) in 9 m 28 s, `D5` → `10 d5 01`, `D6` →
      `10 d6 01`, `D7` reboot. The band reconnects and reports `V1.0.6.20`,
      serial `32093/40834829`, hardware `V0.82.17.3`; nothing bricked.
      A first attempt that sent `D6` without `D5` timed out with no reply —
      direct hardware evidence that the writer is state-gated. See
      [docs/signature-and-bypass.md](docs/signature-and-bypass.md).
- [x] **D5-only bypass test (2026-11-28).** A version-patched `1.0.6.21`
      image was uploaded to the inactive slot, then only `D5` was sent. The
      band returned `status=0x43 FAILED`; no `D6`, no product-header change.
      The band rebooted and still reports `V1.0.6.20`; the bypass does not
      exist. The working auth is the 2021 ECDH (`--auth new`); legacy
      `0x0009` now returns `0x07`. See
      [experiments/2026-11-28-d5-bypass](experiments/2026-11-28-d5-bypass/README.md).
- [x] No-open options documented in [docs/no-open-path.md](docs/no-open-path.md).
- [x] Zephyr out-of-tree board skeleton (`firmware/boards/renesas/miband6`):
      DA14697, 512 KB SRAM, 32 MB QSPI map, console UART, GPIO, RTC, watchdog.
- [x] Diagnostic application and a `CONFIG_XIP=n` SRAM variant for the first
      no-write experiment.
- [x] Bootstrap and build scripts with explicit host-tool checks.
- [x] Toolchain installed without root: Zephyr `main` 4.5.99, SDK 1.0.1,
      CMake/Ninja/West from PyPI. See [docs/toolchain.md](docs/toolchain.md).
- [x] Board and app compile: XIP 45,656 B flash / 10,824 B RAM; RAM variant
      54,968 B; `da1469x_dk_pro` smoke build 45,680 B. Re-verified with the
      pinned toolchain on 2026-11-29: XIP and base-0 both 46,516 B flash /
      10,600 B RAM; `zephyr.fw` 47,540 B, boot contract PASS.
- [x] Read-only J-Link connect/dump scripts and a GDB RAM-boot script.
- [x] Safe diagnostics plan and experiment log template.
- [x] Decision records: RebbleOS as the new firmware base
      ([0003](docs/decisions/0003-rebbleos.md)), read-only before any flash
      write ([0002](docs/decisions/0002-read-only-first.md)); the Zephyr ADR is
      superseded.

- [x] Calibration block writer decoded (2026-11-30): the six records are
      `0x07` (2 B → `param+0x0a`, fallback `0x32`), `0x40` (2 B → `+0x12`),
      `0x41` (1 B → `+0x14`), `0x42` (1 B signed → `+0x15`), `0x43`
      (2 B → `+0x16`), `0x44` (2 B → `+0x18`); the earlier `0x02` was a
      misread. `cmac_boot_test.c` now has 39 checks. See
      [experiments/2026-11-28-cmac/CALIBRATION.md](experiments/2026-11-28-cmac/CALIBRATION.md).
- [x] `paramflow.py` (2026-11-30): conservative register-invalidating
      dataflow plus a bounded, constant-aware emulator; 5 self-checks. It
      locates `0xe0c0`, all 16 channel reads and the `0x107`/`0x108` calls.
- [x] Area after `.bss` resolved (2026-11-30): `0x20003c8c` is `__bss_end`;
      `0x20003ccc` and `0x20003cfc` are two `{dst,value}` publication
      tables (max 6 and 8 entries) whose counters the stock host zeroes;
      `0x20003d3c` is the crash record. `0x107`/`0x108` are internal CMAC
      app-queue events, not CMI/HCI. See
      [experiments/2026-11-28-cmac/PDC-GLUE.md](experiments/2026-11-28-cmac/PDC-GLUE.md) §5–6.
- [x] **GATT-сервер и цикл соединения в ОС (2026-12-03, offline):**
      [`ble_gatts.c`](experiments/2026-12-02-stage1-chainload/ble_gatts.c)
      собирает ATT-таблицу из описания сервисов (сервис → declaration →
      value → CCCD), обрабатывает Exchange MTU, Find Information,
      Find By Type Value, Read/Read Blob, Read By Type, Read By Group Type,
      Write/Write Command и Handle Value Confirmation, режет ответы по MTU и
      хранит подписку CCCD. `ble_hci_poll()` стал единственным владельцем
      H:4-потока: ACL уходит в `ble_hci_set_acl_handler()`, а Disconnect
      Complete (`0x05`) возвращает связь в `READY`. В ОС добавлены GAP,
      Device Information и vendor-сервис `0x1234` (control point + telemetry
      notify/indicate); `os_main()` после health-gate входит в `os_loop()`,
      поднимает сервер на Connection Complete, зеркалит запись в
      notification и перезапускает advertising после disconnect.
      Новые тесты: `ble_gatts_test.c` — **96 PASS** (discovery, 128-битный
      UUID, MTU/clamping, Read Blob, CCCD, notify/indicate, фрагменты,
      ошибки), `ble_hci_test.c` — **304 PASS** (+20 на ACL-маршрутизацию и
      disconnect). `build.sh` — **736 PASS, 0 FAIL** на тот момент. Это не
      живой прогон:
      pairing/encryption нет, все атрибуты открыты подключившемуся.
      См. [README §GATT-сервер](experiments/2026-12-02-stage1-chainload/README.md).

- [x] **BLE-сервис передачи образа (2026-12-04, offline):**
      [`ble_dfu.c`](experiments/2026-12-02-stage1-chainload/ble_dfu.c) /
      [`ble_dfu.h`](experiments/2026-12-02-stage1-chainload/ble_dfu.h) —
      MIT-сервис `0xFEE0`: control `0xFEE1` (write), data `0xFEE2`
      (write-no-response) и status `0xFEE3` (read + notify). `BEGIN` несёт
      `total(4 LE) | crc32(4 LE)`, `DATA` добавляет байты по порядку, `END`
      сверяет длину и CRC-32; статус — 16 байт (state, error, flags,
      dropped, offset, total, running CRC), ошибки различают длину,
      состояние, переполнение, CRC, короткий образ, отказ sink и opcode.
      Ядро передачи **не касается flash, `Pp`, слотов и счётчиков**: ОС
      подключает verify-only sink и принимает до 256 КиБ, проверяя CRC, но
      ничего не сохраняет и не устанавливает; RAM-sink используется в
      тестах. Замена sink на запись неактивного слота — единственное
      изменение, когда QSPI-драйвер будет доказан.
      `ble_dfu_test.c` — **95 PASS**: CRC-32, раскладка, полная передача,
      инкрементальный CRC, ошибки, рестарт, abort, notify/CCCD, MTU 185 и
      чанки по 181 байту. Сервис подключён четвёртым в `os_main()` и
      `os_loop()`; RAM-образ вырос до 13 203 Б и всё ещё помещается в
      14-КиБ окно, поэтому RAM-сборки переведены на `-Os`.
      `build.sh` — **895 PASS, 0 FAIL** (911 с картой NVMS).
      См. [README §BLE-сервис передачи образа](experiments/2026-12-02-stage1-chainload/README.md).

- [x] **Граф прогресса и гипотезы ускорения (2026-12-05, offline):**
      [`docs/progress-graph.md`](docs/progress-graph.md) — дерево веток
      (A–G), разделение двух критических путей: первый persistent install
      через G2d + G3 + холодную загрузку и собственная OTA через
      warm/cold BLE + DFU + QSPI HAL. Главный вывод: warm-attach CMAC
      **не блокирует** первый install; ближайший шаг — записать OS Qq
      (19 493 Б) в `A+0x20000` тем же стоковым updater-ом, что и G2c,
      добавить retained-breadcrumbs и proof MIT QSPI HAL на scratch-
      секторе. В документе — метрики, риски и 9 гипотез с критериями
      успеха. Живых действий не выполнялось.

- [x] **RAM-rehearsal ОС без записи flash (2026-12-03, live):**
      ОС линкуется в SRAM по `0x20063800` в окне **14 КиБ
      `0x20063800..0x20067000`**
      ([`os_skeleton_ram.ld`](experiments/2026-12-02-stage1-chainload/os_skeleton_ram.ld)),
      загружается через проверенный `0x0032`/subcmd-7 гейт новым
      `M6B`/`W`-шеллом
      ([`upload_shell.S`](experiments/2026-12-02-qspi-read/upload_shell.S),
      312 Б, 8 Б за запрос — диспетчер отдаёт гейту только первый
      9-байтовый кадр), проверяется обратным чтением `M6R` и
      запускается
      [`ramboot.S`](experiments/2026-12-02-stage1-chainload/ramboot.S) с
      `RAMBOOT_ADDR=0x20063800`. Flash, `Pp`, слоты A/B и счётчики не
      адресуются; при сбое — `SYSRESETREQ`, при зависании — watchdog.
      `test_full_boot.py` §2d: 17 проверок сквозной цепочки (upload →
      readback → boot → ADVERTISING, `Pp` и счётчики нетронуты);
      `test_shells.py` §8–10: 24 проверки `M6B`/`W`. Живой раннер —
      [`live_ramboot.py`](experiments/2026-12-02-qspi-read/live_ramboot.py),
      стадии `plan/install/upload/verify/boot/restore`. `build.sh` —
      **722 PASS, 0 FAIL** на тот момент (без `payload.bin`).
- [x] **Живой RAM-rehearsal и граница CMAC (2026-12-03, live):**
      с разрешения владельца выполнены upload (14 069 Б, 1759 блоков,
      sha256 `b42c2cc8…`), `M6R`-readback (совпал) и `ramboot`. Маркеры
      в retained-странице `0x2007F000` подтвердили `os_main`,
      warm-детект (`CODE_BASE=0x35400`, `DATA_BASE=0x4B908`), PDC
      entry 1 и `rc`. **CMAC с хоста не перезапускается:**
      `BUSY_RESET`, снятие клока, `SYNCH_RESET` при поднятом PDC-входе
      и цикл `LDO_RADIO` не запускают стартовый код — сентинелы
      `0xDEADBEEF` в `.data/.bss` (`0x2004B908`, `0x2004E908`,
      `0x2004F588`) выживают, `DATA_BASE` остаётся `0x35400`. Только
      полный `SYSRESETREQ` переинициализирует контроллер. Warm-attach
      (`OS_WARM_ATTACH`) обходит `cmac_boot()`: `LE Set Event Mask`
      получает `04 10 01 00`, затем контроллер замолкает в
      `WAIT_RANDOM_ADDR`; advertising нет, через ~27–39 с watchdog
      возвращает сток. Flash, `Pp`, счётчики и слоты не менялись.
      **Реальный образ CMAC снят read-only** (`0x00552A0C`, `0x16618`,
      sha256 `3cf2bb97…`) и разобран: в нём есть 47-записная HCI-таблица
      с `0x0c03` Reset, `0x1001`, `0x1009`, `0x2001/0x2005/0x2006/
      0x2008/0x2009/0x200a` и 30 вендорских `0xfc..`; прежний вывод
      «CMAC не реализует эти команды» неверен. Вторая таблица
      (`0x14680`, 18 записей) — не «подмножество с advertising»: в ней
      `0x0406/0x041d/0x0c08/0x0c2d/0x1405/0x0c7b/0x0c7c` и
      connection-scoped LE (`0x2013/0x2015/0x2016/0x2019/0x201a/
      0x201b/0x2020/0x2021/0x2022/0x2030/0x2032`), advertising-команд
      там нет. Обрабатывается ровно одна команда на подключение —
      проблема в повторном PDC wake / приёмном пути, а не в наборе
      опкодов. Драйвер CMI внутри CMAC (`0x20003274`) разобран
      по полям; состояние снимается read-only сборкой `--diag-cmi`
      (`0x2004EB7C` → retained `0x2007F000+0x2C0`).
      Следующий шаг — один запуск с `--diag-cmi`: `rd` кольца покажет,
      забрал ли CMAC вторую команду. Запуски `boot`/`all` ограничены
      предохранителем (1 за 6 ч), чтобы снова не увести браслет на
      экран обновления.
      См. [CMAC README §5.1–5.3](experiments/2026-11-28-cmac/README.md),
      [§RAM-rehearsal](experiments/2026-12-02-stage1-chainload/README.md)
      и [§Предохранитель](experiments/2026-12-02-qspi-read/README.md).

## Not validated yet

- [x] An unsigned/modified image rejected by `D5` (2026-11-28: `status=0x43`).
- [x] The unsigned-module route to `Pp` is closed (2026-11-29): all five file
      types, their size limits and the `D2 → D3 → D5 → D6` state machine were
      audited. Only the type-0 `finish` writes `Pp+6`, and `D6` reaches it
      only after the type-0 ECDSA validation. See
      [docs/dfu-state-machine.md](docs/dfu-state-machine.md).
- [x] Correction (2026-11-30): the state after `D5` is chosen by the update
      **mode** at `+0x04`, not by the file type. `D2` accepts only modes
      `0`/`2`, so every type reaches `state = 3` and its `finish`. In
      particular the `type 0x82` decompressor is reachable with CRC-only
      validation, and its block length is not bounded: an offline PoC reads
      0x4000 controlled bytes into a 0x1400 heap buffer. The earlier
      "0x77600-byte block overwrites the live stack" claim was an emulator
      artifact and is corrected below (full boot emulation, §4.6 of the
      experiment): the real DFU worker stack sits *below* the buffer, so the
      forward read cannot reach it.
      [experiments/2026-11-30-decompressor-overflow](experiments/2026-11-30-decompressor-overflow/README.md).
- [x] Offline end-to-end chain, first layout (2026-11-30, **superseded**):
      `0x82` uses the **inactive firmware slot as a temp file**
      (`begin` → `0x5512c`) and writes the decompressed output to **NVMS
      partition 8** ("res part", `*0x2007ad60`) — not back into the slot.
      The slot therefore keeps the staging stream, so `stage.S` copies the
      raw `Qq` image from a high slot offset down to 0, patches `Pp+6`,
      recomputes CRC16 and writes both copies. This proved the slot copy and
      `Pp` logic, but it assumed the stack hijack and an untouched resource
      partition. Full boot emulation invalidated the stack target and the
      `.bss` route supersedes the layout (next bullet). The D2 CRC was
      checked with the stock routine (`0x52424`).
- [x] Full boot emulation (2026-11-30): the payload is run in Unicorn from
      reset through `SysInit` and the idle task. The steady-state heap has
      two free chunks, `0x20008970` (`0xc28`) and `0x20014f68` (`0x1ea00`);
      a `0x82` D2/D5/D6 sequence allocates the decompressor buffer at
      `0x20018f80`, so `Δ = 0x10610`. **Correction (2026-11-30):** this
      omitted that D5 frees both `0x2000` buffers before D6; with the real
      trace the buffer is `0x20014f70` (`Δ = 0xc600`). The real DFU worker
      (`xTaskCreate` entry `0x52785`, stack depth `0x400` words) has its
      stack at `0x2000f490..0x20010490`, i.e. **below** the buffer. The
      forward overflow cannot reach any saved `lr`; `0x2007fe84` in
      `poc_stack.py` is the emulator's `SRAM_TOP - 0x20`, not a device stack.
      A live `total = 0x66F04` would overwrite `.bss` and probably reset, not
      hijack. See
      [experiments/2026-11-30-decompressor-overflow](experiments/2026-11-30-decompressor-overflow/README.md) §4.6.
- [x] `.bss` hijack + RAM shellcode, full offline chain (2026-11-30): the
      resource-handle pointer `*0x2007ad60` is overwritten by a
      `0x65E10`-byte compressed block (the first version used `0x61E00`
      before the D5 buffer-free correction); `0x545b8` reloads it after the
      three `free()` calls and dispatches `vtable[+0xc]` to a
      position-independent shellcode at `0x20018170` (`0x2001c180` in the
      old geometry). The image is embedded
      **inside** the overflow block at slot offset `0x57000`, because
      `0x54d40` must consume the whole declared file size; a trailing image
      would be parsed as a block and return `0x56`. `stage82.py --mode
      bss-ram`, `stage.S` (SCRATCH) and `poc_full_bss.py` run the real
      `malloc`/`free`, `0x545b8`, decompressor, NVMS wrappers and CRC16 on
      the boot snapshot with only the four partition primitives mocked.
      Active A and active B both pass (one slot-independent artifact), and
      `--fail-read` / `--fail-read-at 5` reset without writing `Pp` (the
      latter after four sectors). **Audit (2026-11-29):** the stock
      `0x52628` ignores the program result, so the shellcode now reads the
      copy back and compares it with the source before patching `Pp`;
      `--fail-program 5` leaves `Pp` untouched (guard PASS). Remaining live
      unknowns: SRAM executability, interrupts over the clobbered 400 KB of
      RAM (about 159 KB of `.bss`), and watchdog timing. See §4.8.
- [x] Executor stack and interrupt exposure (2026-11-30): all task stacks
      allocated during boot lie below `0x20014f68`; the DFU worker's TCB is
      `0x20010498` with `pxStack = 0x2000f490`, i.e. below
      `buf = 0x20014f70`. The frames of `0x545b8`, `0x54d40` and the
      shellcode are therefore outside the forward write. Only the main stack
      `0x20033968..0x20034578` (used by exceptions) is inside the read
      window, and the read reaches it last (0xC10 of 0x65E10 bytes). A tick
      or BLE interrupt there can lose its frame and reset the band; it still
      cannot write `Pp`.
- [x] RAM-only handoff, safe first image (2026-11-30): `stage82.py --mode
      ram` builds the same overflow but the shellcode verifies a small
      self-describing image at `0x20060000` (magic `MIB6`, length, CRC-16/
      CCITT-FALSE via `0xdcd08`), sets `VTOR = 0x20060080` (a 32-entry
      vector table with a `+0x40` fault handler), switches `SP` to
      `0x2007c000` and jumps to its reset vector. `poc_full_bss.py
      --ram-image` passes: marker `0x600dc0de`, SP `0x2007c000`, VTOR
      `0x20060080`, **0 additional slot writes by the shellcode**, `Pp`
      untouched, no reset. `--ram-delay 1 --ram-reset` proves the image
      reaches `SYSRESETREQ`; `--ram-corrupt` flips one image byte and the
      CRC guard resets with no marker, no VTOR and no `Pp` write. The
      image ends at `0x20060136`, above the CMAC region and the heap
      terminal (so the concurrent-`malloc` race, AUDIT G, is closed), and
      the stack is below the unreserved top 4 KiB;
      `build_ram` rejects a CMAC overlap, a stack inside the read window or
      a stack in `0x2007f000..`.
      Flash writes are **not** zero: D3 writes the 421 KB staging stream
      to the inactive slot before `finish`, and `0x54d40` rewrites
      resource sectors 0–1 (idempotent for resource v59). The same read
      also overwrites the CMAC image/queues at `0x20035400..0x20050c00`,
      so BLE dies with the handoff and cannot be the success oracle; the
      stock app's WDOG reload (`0xb72`, `0x1fff` before sleep) gives a
      ~29–172 s fallback, longer than the ~1.4 s image delay. A
      lower-than-model `buf` is also not a guaranteed reset:
      `--ram-real-handle` shows the post-return call writing 4 bytes at
      resource offset 6. The active slot and `Pp` have no commit point, but
      the inactive slot becomes non-bootable until an official reflash.
      Also corrected:
      `0xdcd08` is CRC-16/CCITT-FALSE (init `0xFFFF`), not XMODEM (init 0).
- [x] D6 stability basis completed (2026-11-30): `heap_sweep.py` shifts
      `buf` by a synthetic live allocation (22 values, 0…0x8000). Up to
      `0xb58` the lower chunk absorbs it and the hijack passes; `0xb60…`
      gives a null handle (no flash writes, no reset); above ~`0x5800`
      D6 aborts before reading. No run wrote `Pp` or the active slot
      (`unsafe outcomes: 0`). `heap_census.py` scans the whole image for
      main-heap mallocs ≥`0xb50` and finds three: the 0x143c Huami
      notification buffer, a 0xbf7 transient packet builder (freed in the
      same function), and the 0x24d0 SpO2 buffer; none is reachable from
      the `0x1531`/`0x1532` firmware handlers within two call levels.
      Details in `AUDIT.md` §R.
- [x] D6 shift-tolerant artifact (2026-11-30): `stage82.py --mode ram-any`
      builds a 421 401-byte stream whose fake-handle/vtable tables
      compensate for any 8-byte heap shift `d = buf - 0x20014f70` in
      `0..0x5280`; `stage_ram_reloc.S` relocates the test image from
      `0x20060000+d` to `0x20060000` before its checks. `heap_sweep.py
      ... --any`: 19 of 22 values reach the read and all 19 hijack
      (`shift-tolerant stage misses: 0`), `unsafe outcomes: 0`; the three
      above `0x5800` abort before the read. `--ram-corrupt` (with and
      without a shift), `--ram-reset` and `--ram-real-handle` PASS. The
      allocator quantises the shift by `0x20` (`0xb58` → no move, `0xb5c`
      → `0x20014f90`), so the 8-byte tables have margin. Artifact CRC
      `0x7908ec10`. Details in `AUDIT.md` §S.
- [x] **Hardware-validation plan (2026-12-03, offline):**
      `experiments/2026-12-03-hw-validation/README.md`. Главный вывод:
      DA14695 USB kit сам по себе не закрывает вопрос — на нём 32-Mbit
      (`4 МиБ`) MX25U3235F, а не 32-МиБ часть, поэтому `0x21`/`0x34` с
      4-байтовым адресом там не проверить; Pro kit ещё меньше (8 Mbit).
      Рекомендованный стенд — донорский Mi Band 6 `XMSH15HM` (точное
      железо), опционально + USB kit для SWD/UART. План: P0 приёмка,
      P1 read-only инвентаризация, P2 offline `STAGE1_QSPI_SELFTEST`,
      P3 запись в слот A через стоковые обёртки, P4 G3 на доноре,
      P5 разбор результата и проверка отката. Основной браслет не
      участвует.
- [ ] Купить/найти донорский Mi Band 6 `XMSH15HM` (и, при желании,
      `DA14695-00HQDEVKT-U`); затем P0–P5.
- [ ] Zephyr image on a real DA1469x dev kit (UART banner, no flash write).
- [ ] Base-0 boot of a custom `Qq` image through the booter remap.
- [ ] Pin mapping, display/touch/IMU/PPG nodes; the DTS pinctrl is empty.

## Signature check and the DFU path (official image verified on hardware)

The band verifies the Huami signature itself. `validate` (`D5`) moves the
state machine to 2, runs the ECDSA verification (payload `0x54a8c` →
`0x3fb5c`, using the embedded key at `0x18fa87`), and only a success sets
state 3. `upgrade` (`D6`) then runs only in state 3. This was confirmed live:
`D6` alone produced no notification at all and the client timed out, while
`D5` then `D6` on the official image returned `10 d5 01` / `10 d6 01` and the
band rebooted into the same image.

**Consequence:** the original "skip `validate`" bypass does not exist. Without
the Huami private key we cannot make the band accept a modified firmware
image over DFU. `--skip-validate` in `miband6lab` only turns off the host-side
check; the band still rejects an unsigned image at `D5`.

The bootloader barrier is separately resolved. Per the DA1469x datasheet
(6.7.4, 6.11.2), the ROM only verifies an **Ed25519** signature from the image
header's `0xAA22` security section, and only when `SECURE_BOOT` is set in the
OTP configuration script. The official `1.0.6.20` header has an empty security
section (no `AA 33` signature section), so that check is not in force for the
image the band already boots. `HMFWSIGN` is a Huami application trailer; the
ROM does not know it, and the DFU registry has no bootloader type. A flash/OTP
dump would confirm the configuration script, but it cannot change the fact
that the shipped image boots without a boot-format signature.

`dfu flash --skip-validate` still refuses an image without a valid Huami
signature unless `--accept-brick-risk` is passed, so a custom image cannot be
sent by accident.

Exact addresses and the call flow: [docs/signature-and-bypass.md](docs/signature-and-bypass.md).
The complete module/state table, including the size limit and target
partition of every file type, is in
[docs/dfu-state-machine.md](docs/dfu-state-machine.md).

## Blocked on hardware

- [ ] Open the band and photograph the PCB.
- [ ] Identify test pads and confirm SWD/UART.
- [ ] Read OTP configuration (`SECURE_BOOT`, `FORCE_DEBUGGER_OFF`, dev mode).
- [ ] Dump the 32 MB QSPI flash and validate the parser on real data.
      Partial: read path works (2026-12-02, AUDIT §AD); 8 KiB `Pp`,
      16 KiB per slot and a CRC over the full 2.29 MB stock image were
      read without writing. The full 32 MiB dump is still open.
- [ ] Load the SRAM image via SWD (no flash write) and see the UART banner.
- [ ] Measure rails, display/touch buses, sensor interrupts.
- [ ] Complete the board DTS/pinctrl from measurements.

## Hardware needed for the next step

Minimum:

- Xiaomi Mi Band 6 (sacrificial unit is strongly recommended).
- J-Link EDU/EDU Mini or a Black Magic Probe.
- Hot plate or heat gun with temperature control, suction cup, plastic pry tools.
- Multimeter with fine probes; ideally a USB microscope.
- 2.54 mm test hooks or very fine enamelled wire for test pads.
- Bench supply or USB power meter.

Recommended:

- Logic analyzer (8+ channels, 24 MHz+) for QSPI/SPI/I2C.
- Second band or spare display assembly.
- DA1469x dev kit (DA14695 USB or DA1469x Pro) for parallel bring-up and for
  validating the flash image before touching the band.

## Next direction: RebbleOS port (data collection)

The firmware target is now **RebbleOS** (FreeRTOS-Pebble), not a new Zephyr UI
firmware. Data collection is in
[docs/rebbleos-port.md](docs/rebbleos-port.md); the chosen solutions are in
[docs/rebbleos-design.md](docs/rebbleos-design.md); the BLE limits and options
are in [docs/ble-path.md](docs/ble-path.md); the decisions are
[ADR 0003](docs/decisions/0003-rebbleos.md),
[ADR 0004](docs/decisions/0004-rebbleos-v1.md),
[ADR 0005](docs/decisions/0005-mit-ble-ota.md) and
[ADR 0006](docs/decisions/0006-live-risk-gate.md).

Chosen for v1: a first base-0 image installed over BLE through the `0x82`
decompressor overflow (SWD remains the fallback for bring-up), 144×168 1:1
letterbox with an on-screen button bar, touch gestures mapped to the four
Pebble buttons, FreeRTOS 11 + `ARM_CM33_NTZ`, DA14695 dev kit for bring-up
and a sacrificial band for the panel/touch. BLE is mandatory and now has a
path: the stock DFU cannot install a custom image, but the overflow can, and
the MIT firmware can drive the band's factory CMAC controller over HCI. The
firmware is MIT-only: NimBLE replaces btstack, the vendor SDK stays out, and
the CMAC image is read from the untouched stock slot instead of being
redistributed.

Key facts gathered 2026-11-28 (from the upstream trees at `jwise/…@298b239` and
`pebble-dev/RebbleOS@0c0fe35`):

- RebbleOS uses FreeRTOS **9.0.0** with only the `ARM_CM4F` port in-tree; the
  DA14697 is Cortex-M33, so a `ARM_CM33_NTZ` port (FreeRTOS ≥ 10.2) or the
  Renesas SDK port is required.
- The HAL is small (~20 `hw_*` functions), but the drivers are not.
- RebbleOS expects a 144×168 8-bit framebuffer (24,192 B), a 30 KB RTOS heap,
  90 KB app / 10.5 KB worker / 18 KB overlay regions.
- BLE is HCI to a CC2564B or a Nordic SoftDevice. The band has neither: its
  radio is an integrated CMAC, but the CMAC image is shipped inside the stock
  payload (`0x15260c`, 91,672 bytes) and exposed over HCI (datasheet §14).
  The CMI transport is now fully decoded: two 0x200-byte ring blocks at
  `0x0084ffe8` (CMAC→host) / `0x008501e8` (host→CMAC), header
  `magic(0xa55a)/flags/wr/rd`, a 504-byte stream, PDC signal and `CMAC2SYS`
  IRQ. Commands on the wire are plain H:4
  (`01|opcode|plen|params`); the `05|a0|a1|a2|len|payload` envelope is the
  controller's internal message queue (`0x95b8`/`0x4254`), not the ring
  format (corrected 2026-12-03; see the CMAC README §5.7). The CMAC
  replies with ordinary H:4 events/ACL. See
  [docs/cmi-hci-transport.md](docs/cmi-hci-transport.md),
  `experiments/2026-11-28-cmac/cmi_model.py`, the MIT ring driver
  `experiments/2026-11-28-cmac/cmac_cmi.c` and the MIT loader
  `experiments/2026-11-28-cmac/cmac_boot.c`. The RNG path (TRNG seed into
  the controller PRNG) and the image parameter block are decoded. The
  command table is decoded too: `a0` is a channel class, `0x0805` carries
  an HCI command with the opcode in `a2` (39 calls, 16 exact standard
  parameter lengths), and the CMAC has an 18-entry opcode table at
  `0x14680`. See `experiments/2026-11-28-cmac/hci_map.py` and
  `tools/src/miband6lab/hci.py`. The board-level PDC/IRQ glue is written
  too (`experiments/2026-11-28-cmac/cmac_pdc.c`, 42 host checks): the PDC
  entry is found by `entry & 0x101a == 0x101a`, the trigger is an index
  write to `0x50000294`, the ack is bit 1 of `0x50000028`, and `CMAC2SYS`
  is mask `0x1c00` in `0x40002000` cleared by writing `2`. The four shared
  structs are identified: three are CMAC bookkeeping and `0x0084f644` is a
  CMAC crash record (`0xdeadbeef` + exception frame + `CFSR/HFSR/DFSR/
  BFAR/MMFAR`), readable with `cmac_crash.c` (32 host checks). See
  `experiments/2026-11-28-cmac/PDC-GLUE.md`. The
  remaining work is calibration field names, not a controller.
- The display is 152×486 AMOLED vs Pebble's 144×168; input is touch-only vs
  four buttons. Decided in [ADR 0004](docs/decisions/0004-rebbleos-v1.md):
  144×168 letterbox plus an on-screen button bar, gestures mapped to buttons.
- The flash driver writes raw sectors; on DA14697 the QSPI is XIP, so erase/
  program must suspend XIP or run from SRAM.
- Installing a custom image is not possible through the stock DFU
  (`HMFWSIGN`), but the `0x82` decompressor overflow installs it over BLE;
  SWD is only the fallback. After installation, a custom BLE OTA is possible.
- Licensing: RebbleOS, neographics and libpebble2 are MIT; FreeRTOS 9 is
  GPLv2 + exception (replace with 11); btstack is BSD-3 with a non-commercial
  clause (replace with NimBLE); the Renesas BLE SDK is proprietary, and the
  CMAC image is proprietary but device-resident and not redistributed.

Still to decide/collect (P0): calibration field names, panel init sequence and
bus (the DDICs are known: NT37350 / RM69091 / RM69092), CYTTSP5 touch
protocol, SWD/OTP state, and a first custom-image boot test. The MIT CMI
transport (ring, frame, flags, RNG, parameter block) and the HCI command
mapping are decoded; development can start on a DA14695 dev kit without
touching the band.

## Next action

**G0b пройден (2026-12-03).** Живой read-only probe подтвердил реальную
часть: **Winbond W25Q256JW, 32 МиБ, 1.8 В**, JEDEC `EF 80 19`, SR1 `0x00`,
SR2 `0x02` (QE), `CTRLMODE 0x25B3 -> 0x25BE -> 0x25B3`. Флеш, `Pp` и
загрузчик не трогались; vtable восстановлена (`02 01`).

Офлайн-связка probe с компилируемым stage-1 и CMAC/OS-путь уже сделаны.
**G2c выполнен (2026-12-03):** в неактивный слот A записан chainloader
stage-1 `stage1-boot.fw` (52 752 Б, sha256 `22691960…`): 13 секторов,
полный read-back, `Pp` и слот B не тронуты, контрольный G0 — 17/17 PASS.
Это обратимая live-запись: `Pp` по-прежнему указывает на сток B, ребута
не было. Отчёт: `experiments/2026-12-02-qspi-read/G2C-REPORT.md`.
**RAM-rehearsal выполнен на браслете (2026-12-03, live):** полная
цепочка «BLE → SRAM → настоящая ОС» прошла без записи flash. Образ
линкуется по `0x20063800` (окно 14 КиБ `0x20063800..0x20067000`),
`upload_shell` принимает `M6B`/`W`-блоки по 8 Б, `ram_shell` проверяет
окно обратным чтением, `ramboot` ставит `VTOR`/`MSP` и запускает ОС.
Последняя сборка — 14 069 Б (1759 блоков, sha256 `b42c2cc8…`),
readback совпал, маркеры подтвердили warm-детект и PDC entry 1.
**ОС пока не вещает:** CMAC нельзя перезапустить с хоста (см. выше);
warm-attach доходит до `WAIT_RANDOM_ADDR`, затем watchdog возвращает
сток через ~27–39 с. `Pp`, слоты, счётчики и QSPI не адресовались.

Следующий шаг сужен до одного вопроса: забирает ли CMAC вторую команду
из C2S-кольца. Для этого `live_ramboot.py` получил сборку `--diag-cmi`
(снимок драйвера CMI `0x2004EB7C` в retained-страницу) и предохранитель
запусков `boot`/`all` — не больше одного за 6 часов, потому что серия
неудачных загрузок и есть причина экрана «connect to app to update
again». Нужен **один** прогон с `--diag-cmi` на заряженном браслете:
`rd` кольца, снятый после таймаута, отделит «не забрал» от «забрал, но
ответ не дошёл».

Дальше — варианты после RAM-rehearsal: (1) по результату диагностики
либо чинить повторный wake/приёмный путь, либо повторять стоковую
последовательность инициализации CMAC (`0xFC..`/`0x20..`) и разбирать
её события, чтобы warm-attach дошёл до advertising; (2) живой прогон
BLE bring-up на DA14695 dev kit; (3) дописать в слот A ОС (`+0x20000`)
и секторы счётчика — это ещё ~3 МБ, текущая 8-байтовая оболочка для
этого не годится, нужен потоковый путь; (4) продолжать офлайн:
GATT-сервер уже подключён к `os_main()` (GAP, Device Information,
vendor control/telemetry, notify/indicate, disconnect → re-advertise),
поэтому следующий слой — pairing/encryption (SMP), регистрация сервисов
Huami-2021 и/или NimBLE.
G3 (`Pp.update = A`) и G4 (`Pp.active = A`) по-прежнему запрещены:
по проектной трактовке booter входит в upgrade-слот при
`active != update`, поэтому G3 — это потенциально первый запуск
stage-1, а его QSPI HAL живьём ещё не проверен. Полный
план — `experiments/2026-12-02-qspi-write/LIVE-PLAN.md`.

Current state: the band (`FF:F2:93:A3:A5:A3`, bonded, bound to Mi Fitness) has
been re-flashed with the official `1.0.6.20` through authenticated DFU and
still reports `V1.0.6.20`. The pairing key is in `authkey.txt`
(`<redacted pairing key>`). No unsigned or modified image has been
committed; the `1.0.6.21` D5 probe wrote only to the inactive slot. Note: a
bare `D2` (no parameters) answers `10 d2 02` — that is an invalid-argument
status, not a state query; `D2` needs the 20-byte size/CRC/chunk/type payload.

The no-open DFU path is proven for an **official** image, but not for a
custom one: the band verifies `HMFWSIGN` itself in `D5`, so a modified image
should be rejected before `D6`. The remaining options, in order of increasing
cost:

1. **Rejection confirmed on hardware (2026-11-28).** A version-patched
   `1.0.6.21` image was uploaded to the inactive slot and only `D5` was sent.
   The band returned `status=0x43 FAILED`; no `D6`, no product-header change,
   and the band still reports `V1.0.6.20`. Details:
   [experiments/2026-11-28-d5-bypass](experiments/2026-11-28-d5-bypass/README.md).
2. If `D5` had succeeded, the bypass would exist; only then consider `D6`,
   and only on a sacrificial band. It did not.
3. The DFU route for custom firmware is closed without the Huami private key.
   Remaining routes: open the band and use SWD/JTAG (if OTP allows), look for
   a vulnerability in the verifier or another DFU module, or find another way
   to write flash. The module/state-machine variant of "another DFU module"
   was audited and closed on 2026-11-29: type `2` writes to the resource
   partition and its `finish` does not touch `Pp`; the type-0 `finish` is the
   only caller of the product-header writer. A correction on 2026-11-30: the
   `type 0x82` `finish` *is* reachable (the state depends on the update mode,
   not the type), it uses the **inactive slot as a temp file** and writes the
   decompressed output to **NVMS partition 8** (the resource partition), and
   it contains a heap overflow. The offline chain now covers staging →
   overflow → `.bss` pointer hijack → RAM shellcode → slot copy/`Pp` (both
   active slots, fail-safe guards) and a **RAM-only** variant that runs a
   verified image at `0x20060000` without writing the slot or `Pp`; see
   [docs/dfu-state-machine.md](docs/dfu-state-machine.md) and
   [experiments/2026-11-30-decompressor-overflow](experiments/2026-11-30-decompressor-overflow/README.md)
   §4.8–§4.9. The DFU worker stack is *below* the decompressor buffer, so
   the 400 KB read does not touch the executing frames; only the main stack
   used by interrupts is inside the window, near its end. Remaining live
   unknowns: the real `buf` address, SRAM executability, interrupt survival
   and watchdog timing. The next live step is the RAM-only handoff (no flash
   commit), not the `Pp` patch.

   **Live staging result (2026-11-30):** the delivery path is now confirmed
   on the band. `D2(type=0x82, mode=0) → D3 → D5` with a 9,248-byte probe
   (`total=0x2420`, CRC32 `0x61abeb2c`) returned `D5 status=0x01`; `D6` was
   not sent. The band still reports `V1.0.6.20` (battery 87%), and only the
   inactive slot received the staging stream, so `Pp`, the active slot and
   the resource partition are unchanged. This proves the byte stream and the
   CRC/geometry, not the overflow: without `D6` the decompressor never runs.

   The same probe through `D6` returned `status=0x56`, the `0x545b8` error
   branch: `0x54d40` returned 0 after reading the block (offline shows exactly
   two slot reads, the 9-byte header and the 0x2420 body). The band stayed on
   `V1.0.6.20` (battery 90%), with `Pp`, the active slot and the resource
   partition untouched. The short overflow and the free of the corrupted
   chunks are therefore survivable on real hardware, but the run does not
   reveal Δ or prove that the three chunks are adjacent.

4. **Older official firmware does not help (2026-11-29).** Authentic archives
   of `1.0.0.34` and `1.0.1.36` were found and verified (`1.0.1.36` MD5
   matches Gadgetbridge). `1.0.0.34` has the same public key, the same
   secp256k1 parameters and a byte-identical ECDSA wrapper; its `D5`/`D6`
   state logic is the same. The firmware `begin` does not check the version,
   so a downgrade is allowed, but it does not weaken the signature policy.
   Only the unavailable factory `0.1.0.49` remains as a candidate. See
   [docs/signature-and-bypass.md](docs/signature-and-bypass.md).
5. Zephyr work continues independently: the base-0 image (`MODE=zero WRAP=1`)
   builds and passes `dfu inspect`, so the software side is ready for the
   moment a write path exists.

**Boot emulation result (no band):** the heap base is now known. After the
real `SysInit` and idle-task cleanup the free list is
`0x20008970` (`0xc28`) plus `0x20014f68` (`0x1ea00`); a `0x82` D2/D5/D6
sequence allocates the decompressor buffer at `0x20014f70`
(`Δ = 0xc600`; the first model's `0x20018f80`/`0x10610` kept the D2 data
buffers live, but D5 frees them). This closes
the heap-base question and **invalidates the stack hijack**: the DFU worker
(`xTaskCreate` entry `0x52785`, stack depth `0x400` words) has
`pxStack = 0x2000f490` and a top of `0x20010490`, which is `0x4AE0` *below*
the buffer. The read only writes upward, so no saved `lr` is reachable.
`poc_stack.py` puts the stack at `SRAM_TOP - 0x20` (`0x2007fe84`), which is
an emulator artifact, not the device layout. A live read that leaves SRAM
(or the old `total = 0x66F04` with the old buffer) would overwrite `.bss`
from around `0x20054000` and probably reset; it must not be sent.

The allocator route remains **tested and closed**
(`experiments/2026-11-30-decompressor-overflow/poc_alloc.py`, real
`malloc`/`free` in Unicorn). A short block (`total = 0x2420`) corrupts the
neighbour chunk headers at fixed offsets and deterministically merges them
into one chunk at `buf-8` for every heap shift — but the next decompressor
request always reuses that merged chunk, and the DFU session's two `0x2000`
buffers merge with it on release (`0x5428`), so the free list cannot be
redirected to a fixed address.

The next question was no longer the length but a target **above** the buffer.
The nearest global used right after the read is the queue handle
`*0x2005bc28` (offset `0x42CA8` from `buf`); the farthest is the resource
device pointer `*0x2007ad60` (`0x61DE0`).

**`.bss` target proved offline (2026-11-30):** the far pointer works.
`0x545b8` reloads `*0x2007ad60` after `0x54d40` returns and passes it to
`0x526c8`, which dispatches `vtable[+0xc]` through `0xe7ad6`. With
`L = 0x65E10` the read reaches `*0x2007ad60`, the fake handle at
`0x20017f70` gets control, and the three `free()` calls still rebuild a
consistent free list if the `out` and tail chunk headers are preserved in
the stream. `poc_bss.py` runs the real `malloc`/`free`, `0x545b8`,
`0x54d40` and `0x32540` on the boot SRAM snapshot and stops at the trap with
`r0 = 0x20017f70`.

Two details matter:

- a store block cannot carry the overflow, because the decompressor requires
  `csz == usz + 9`; the overflow block must be a *compressed* block, whose
  declared length is ignored. The PoC reuses the second block of the
  official `PANGU_L_59.res` for that, and a first store block restores
  resource sectors 0 and 1;
- the real `*0x2007ad60` handle (`0x2000a738`) and the slot handles
  (`0x2000a5f8`, `0x2000a648`) sit *below* `buf`, and their vtables are in
  flash, so the handle itself cannot be corrupted; only the pointer at
  `0x2007ad60` can, after the read.

**Full chain proved offline (2026-11-30):** `poc_full_bss.py` now runs the
`.bss` hijack through the RAM shellcode, the 12-sector slot copy, the `Pp`
patch and the reset request. It uses the real NVMS handles from the boot
snapshot and only mocks read/erase/program/pointer with a bytearray flash.
Active A and active B both pass, and `--fail-read` resets without writing a
slot sector or touching `Pp`; `--fail-read-at 5` does the same after four
sectors. **Audit (2026-11-29):** `0x52628` ignores the return of `0xe7d7e`,
so the shellcode now reads the copy back and compares it with the source
before the `Pp` write; `--fail-program 5` leaves `Pp` untouched. Remaining
before a live attempt: the real partition-8 write of sectors 0/1
(idempotent if the band's resource is 59), interrupts touching the
overwritten 400 KB of RAM (about 159 KB of `.bss`) during the read, SRAM
executability, and watchdog timing. See
`experiments/2026-11-30-decompressor-overflow/README.md` §4.8.

The staging half is no longer theoretical: the D5-only run above proved that
the band accepts the `0x82` stream and our CRC, and the `D6` run returned the
expected `0x56` error without harming the band. The remaining work is the
real-hardware behaviour of the res/SRAM side effects, not the exploit logic.

**Decision (ADR 0005):** BLE is required for updates, and the stock DFU
cannot install the first custom image; the `0x82` overflow can, and the
RAM-only handoff is the safe first step. The CMAC study is complete: the
controller image is in the stock payload, CMAC exposes HCI, and the chosen
path is an MIT host (NimBLE) plus a clean-room CMI/HCI transport that loads
the factory blob from the untouched stock slot. The Renesas SDK (fast, not
MIT) and an external nRF52 + NimBLE (MIT, hardware mod) remain fallbacks.

**Ресурсный парсер раздела 8 (2026-12-02, офлайн):** маршрут §V7.1 пройден
до конца на «горячем» пути отрисовки. Подтверждено: D6 пишет распакованные
блоки в раздел 8 (`*0x2007ad60`, открывается в `0x113d8` как id 8)
последовательно с offset 0 и без подписи, а тот же handle читает парсер
(`0x91ef0`/`0x91fb8`/`0x91ed0`). Формат пака восстановлен: 32-байтный
заголовок, `count` в `+32`, `u32`-смещения от `+36`, база `36+4*count`;
заголовок ассета — 8×u16 (`'BM'`, тип, w, h, …, count, режим). Переполнения
не найдено: таблица подобъектов аллоцируется точно (`malloc(4*hdr[6])`),
«BM»-путь жёстко ограничен `total <= 0xFF` и `hdr[6] == 2`, а блит `0x287e4`
сам режет w/h по прямоугольнику поверхности (`[ctx+8..0xe]`), поэтому
большие w/h из заголовка в кадр не пишутся. Таблица LANG `0x92650`
тоже проверена: размер блоба ограничен `(value & 0xfff) + 1 <= 0x1000`,
аллокация точная, всё остальное — чтения. Маршрут «ресурсный парсер»
закрыт; следующий приоритет — потребители канала 2021
(`0x52040`, `0x50ce0`/`0x50d64`, тип-3 ветка `0x519ac`), которые не стоят
за гейтом `P0_25`. Детали — AUDIT §X.

**Канал 2021 разобран (2026-12-02, офлайн):** путь
«`0x0016`/`0x0017` → `0x519ac`/`0x51948` → `0x51ee8` → RPC» пройден
целиком. Транспорт без гейта `P0_25`; кадр — TLV с однобайтовыми
varint’ами, ридер `0x52190`/`0x521ae` проверяет остаток перед каждым
чтением и отвергает усечённые кадры. Тип 3 — фрагментированный запрос:
запись команды ищется в таблице `0x2005baf4` (8 записей), буфер
аллоцируется ровно `total + 8 + pad` через `[entry+4]` (потолок
`0x2800`), фрагменты копятся с проверкой `acc + len <= total + 8 + pad`,
затем расшифровка блоками по 16 байт и CRC32 по `total + 4` байтам;
только после этого вызывается `[entry+0x24]`. Сборка ответа (`0x516e0`,
`0x52040`) и писатель `0x5234e`/`0x52362`/`0x5237c`/`0x5239e` тоже с
проверкой остатка. Гейт `0x132a4` оказался не аутентификацией, а
реестром токенов соединения: `0x132a4(v)` ищет `v` среди `u32`-токенов
восьми слотов `0x200542b0+0xd8`, токен инициализируется `-1` и
циркулирует в открытом виде (`0x518e8` → `0x516e0` → кадр), а команда
`0x0000` вообще без гейта и отдаёт список сервисов. Итог: канал даёт
**pre-auth RPC с payload до `0x2800` байт и CRC32**; переполнений в
разборе/сборке нет, остаётся поверхность восьми обработчиков
`[entry+0x24]` (`0x509ac`, `0x50af8`, `0x140b5`, `0xe805`, `0x4f4e1`,
`0x4fd09`, `0x4fcd1`, `0x11011`). На тот момент на железе ничего не
запускалось; 2026-12-02 канал использован живьём (см. ниже §AB).
Детали — AUDIT §Y.

**Переполнение в обработчике `0x32` (2026-12-02, офлайн):** в exec-функции
команды `0x32` (`0x4f4e0`), подкоманда 7, счётчик читается из payload
(`u16`) и **не проверяется** против размера массива: `memset(0x2005b84c,
0, 0x294)`, затем цикл пишет три `u16` подряд по `0x2005b84c + 6*i` для
`i < count`. `0x294 = 110*6`, проверки `count <= 110` нет, ошибка ридера
внутри цикла игнорируется. Итог — линейная запись `6*count` байт по
`.bss` от `0x2005b84c`; первые `⌊len/6⌋` записей (до 1706 при payload
`0x2800`) полностью контролируются, дальше идёт `0xff`. Сразу за
буфером: четыре указателя `0x2005bae0…`, счётчик команды `0x00`
(`0x2005baf0`) и контекст `CH = 0x2005baf4` (таблица команд `+0x04…+0x20`,
`count +0x104`, поток `+0x110`, очередь `+0x118`, vtable гейта `+0x120`,
сессия `+0x124`). `count = 162` покрывает `CH+0x120` (не `+0x124`),
`count = 163` — и `+0x124`; предел по адресам — `count ≤ 0x4486`.
Гипотеза: восстановить статические поля `CH`, положить
шеллкод в тот же блок и подменить `CH+0x120` (гейт вызывает
`[CH+0x120][0]`), либо поставить `CH+0x104 = 1` и `CH+0x04` = фейковую
запись с `flags = 0` и `[+4]` = шеллкод — тогда `0x51b28: blx r3`
срабатывает без гейта.

**Обновление 2026-12-02:** токен выдаёт сама auth (успешный `cmd 5`,
`0x12f40`), `--auth new` шлёт `value=0` — отдельного «ключа токена» нет.
Живьём: гейт `0x0032` открыт, транспорт 67 фреймов проверен, а `exec`
(вариант 1) дал code-exec: переполнение восстановило `CH`, поставило
`CH+0x120` → фейковую таблицу (`[0]` шеллкод, `[4]=0x132e5`), триггер
`blx` записал `token=0x41` в слот 1, проба `value=0x41` прошла.
Подробности и логи — AUDIT §AA/§AB. DFU/flash/stock-слот не трогались.

## Answer: what is possible without opening the band (2026-11-30)

Short answer to "run/install a first custom image over BLE without opening":

1. **Run one — yes, with caveats.** `stage82.py --mode ram` turns the
   `0x82` overflow into a RAM handoff: the shellcode verifies a small image
   placed at `0x20060000` (magic, length, CRC-16/CCITT-FALSE via the stock
   `0xdcd08`), above the heap terminal and CMAC so `malloc` cannot
   overwrite it, checks `SP`/reset-vector, sets `VTOR = 0x20060080` (a
   32-entry table with a fault handler) and `SP = 0x2007c000`, and jumps.
   The test image writes the marker, waits a bounded time, then requests a
   reset, so a live test cannot hang with interrupts off; an unexpected
   fault after `VTOR` also resets. `poc_full_bss.py --ram-image` passes
   with marker `0x600dc0de`, SP `0x2007c000`, VTOR `0x20060080`, **0
   additional slot writes by the shellcode**, **0 `Pp` programs**, `Pp`
   untouched and no reset; `--ram-corrupt` resets without a marker;
   `--ram-delay 1 --ram-reset` proves the image reaches `SYSRESETREQ`. A
   corrupt image/CRC failure costs a reboot, not a brick — but a
   lower-than-model `buf` can leave the real resource handle in
   `*0x2007ad60` and make the post-return call write 4 bytes at resource
   offset 6 (no `Pp`, but a resource-header write). Other caveats from the
   audit: the decompressor still rewrites resource sectors 0–1 inside
   `0x54d40` (idempotent only for resource v59), the `0x82` staging transfer
   (D3) overwrites the **inactive** slot with a non-bootable stream (the
   shellcode's zero writes do not undo it), the same read overwrites the
   CMAC image/queues at `0x20035400..0x20050c00` (BLE dies, so success is
   only the reset timing or a visible effect), and the real
   `Pp.active`/`Pp.update` were never read (the PoC uses `update=0`). The
   stock app's WDOG reload (`0xb72`; `0x1fff` before sleep) gives a
   ~29–172 s fallback, longer than the ~1.4 s image delay.
2. **Persist one — possible over BLE, but not safely without stage-1.**
   `stage82.py --mode bss-ram` copies a real `Qq` image to the inactive slot
   and patches `Pp+6` (update), leaving `Pp+2` (active) on the stock slot.
   That is a first custom image over BLE. The booter itself does not write
   the product header (AN-B-093 §4.3.10; DA1469x datasheet §6.7.4); the SDK
   is supposed to commit `active = update` at start-up, but the commit is
   not in the MIT SUOUSB example and was not located in `1.0.6.20`. Do not
   rely on it: keep `active = stock`, `update = custom`, and make the custom
   image carry a stage-1 boot counter that writes `update = active` after N
   failed boots. Until that stage-1 and a known-good QSPI driver exist, a
   persistent image that crashes is a bootloop, not a safe trial. The
   rollback logic is modeled by
   [`stage1_model.py`](experiments/2026-11-30-decompressor-overflow/stage1_model.py)
   (healthy, crash, torn counter write, torn `Pp` write, retry: all PASS);
   the QSPI driver itself is still to be written.
3. **The heap base is now bounded, not measured live.** The whole RAM chain
   is tied to `buf = 0x20014f70` from the post-boot snapshot and the real
   D2/D5/D6 allocator trace. The complete shift sweep (AUDIT §R1) gives
   hijack, a no-op null handle, or an early abort, never a
   `Pp`/active-slot write; the shift-tolerant `--mode ram-any` artifact
   (AUDIT §S) actually hijacks at every upward shift the heap can produce
   (19/19 read cases, `0..0x5010`, tables cover `0..0x5280`). BLE exposes
   no oracle to measure the real value. The census of main-heap
   allocations ≥ the `0xb50` small-chunk slack finds three, none reachable
   from the DFU characteristic handler (AUDIT §R2), so a live value other
   than `0x20014f70` needs a running sensor app. Calibrate it on a second
   band or a dev kit if one becomes available; do not iterate blindly on
   the only band.
4. **Fully MIT + BLE is possible on one unopened band, with one condition.**
   The DA14697 BLE controller image is not in ROM/OTP: it sits inside the
   stock payload at `0x15260c` (91,672 bytes, M0+ vector table, reset
   `0x12639`). Loader `0x1408e4` copies it to `0x00835400` and programs the
   `CMI_*` registers; `CMI_CODE_BASE_REG` keeps only bits 18:10, so
   `0x20035400` reads back as `0x35400` and `orr 0x800000` yields
   `0x00835400`. The datasheet (§14.1/§14.2.1) says CMAC provides HCI, and
   the vendor `ble_mgr` is the host, not the controller. The mailbox layer
   of `CMAC v1.0.0` is plain H:4: the RX parser `0x995c` accepts
   `01|opcode|plen|params` and `02|handle|len|data`, and the TX path
   `0x1d86` emits H:4. The `05|a0|a1|a2|len|payload` envelope is the
   controller's internal queue (builder `0x1401b8`, wrapper `0x1410ec`,
   dispatcher `0x95b8`/`0x4254`). The ring layer and both layers of the
   frame are decoded. The
   MIT firmware can read the blob from the untouched stock slot, load it,
   and run NimBLE over a clean-room CMI transport; no Renesas code or blob
   enters the MIT artifact. The transport itself is no longer unknown: two
   0x200-byte ring blocks (`0x0084ffe8` CMAC→host, `0x008501e8` host→CMAC)
   with a `magic(0xa55a)/flags/wr/rd` header, a 504-byte stream, a PDC
   signal and the `CMAC2SYS` IRQ. See
   [docs/cmi-hci-transport.md](docs/cmi-hci-transport.md) and
   [`cmi_model.py`](experiments/2026-11-28-cmac/cmi_model.py) / MIT driver
   [`cmac_cmi.c`](experiments/2026-11-28-cmac/cmac_cmi.c) / MIT loader
   [`cmac_boot.c`](experiments/2026-11-28-cmac/cmac_boot.c). The condition
   is that the stock slot must never be erased (stage-1 keeps `Pp.active`
   there); the MIT ring driver and loader are written and host-tested, but
   have not run on hardware yet. A vendor-SDK build is
   possible but not MIT; an external nRF52 is MIT but needs opening. The
   full decision matrix, CMAC evidence and stage-1 design are in
   [docs/install-path-answer.md](docs/install-path-answer.md)
   and [`cmac_descriptor.py`](experiments/2026-11-28-cmac/cmac_descriptor.py).

The full audit (severity, evidence, fixes and residual risks) is in
[experiments/2026-11-30-decompressor-overflow/AUDIT.md](experiments/2026-11-30-decompressor-overflow/AUDIT.md).

Recommended order ([ADR 0006](docs/decisions/0006-live-risk-gate.md)):
read `Pp`/calibrate `buf` on a second band or dev kit → force the resource
partition to v59 with the official `.res` over BLE → live RAM-handoff test
with a visible success signal → official reflash to restore the inactive
slot → build and offline-test the stage-1 boot manager
(counter in the custom slot tail + MIT QSPI driver) → persistent RebbleOS
trial with `active = stock`, `update = custom` → commit `active = update`
only after the trial survives repeated boots. Do not write `Pp` on the only
band before the stage-1 path is proven.

Repeatable official reflash (safe, no image change):

```sh
cd tools
PYTHONPATH=src python3 -m miband6lab dfu flash \
    /tmp/opencode/official/PANGU_L_1.0.6.20.fw \
    --address FF:F2:93:A3:A5:A3 --key-file ../authkey.txt --auth new --timeout 60 --yes
```

Keep the phone's Bluetooth off during the write and the band awake on the
charger. MTU 23 gives ~4 KB/s, so expect ~10 minutes per image.

Opening the band and soldering to a test pad remain the only route to a
guaranteed recovery. Do not start a flash write without an accepted brick risk.
