# Stage-1 read-only test image (2026-12-02)

Цель безопасного шага: собрать stage-1 с `stage1_resolve_slots()` в
настоящий `Qq`-образ, но с HAL, который **не умеет писать во flash**.
Образ читает `Pp` и сообщает, что stage-1 сделал бы при текущих слотах,
однако `program`/`erase` всегда возвращают ошибку. Поэтому даже ошибочный
вызов `stage1_install()` или `stage1_commit_custom()` не меняет ни байта.

Железо не трогалось: это офлайн-сборка и хостовый тест.

## Что именно доказывается

| Инвариант | Как обеспечен |
|---|---|
| Нет записи во flash | `diag_program`/`diag_erase` возвращают `-1`; счётчики попыток видны в отчёте |
| Нет программирования QSPI | чтение идёт через alias `0x36000000`, регистры не трогаются |
| Нельзя закоммитить без CMAC | `diag_no_cmac()` всегда возвращает 0 → `ERR_NO_BACKUP` |
| Стоковый слот защищён | `stock_guard()` в ядре stage-1 плюс отказ записи в принципе |
| 4 КБ не на стеке | секторный scratch в `qspi_stage1.c` статический (стек Zephyr — 2 КБ) |

## Файлы

| Файл | Что это |
|---|---|
| [`../../firmware/app/src/stage1_diag.c`](../../firmware/app/src/stage1_diag.c) | board glue: read-only HAL и отчёт |
| [`../../firmware/app/src/stage1_diag.h`](../../firmware/app/src/stage1_diag.h) | интерфейс и host-хуки |
| [`stage1_diag_test.c`](stage1_diag_test.c) | хостовый тест: 6 сценариев, flash не меняется |
| [`build.sh`](build.sh) | тест + сборка образа, без железа |
| [`stage1-readonly.fw`](stage1-readonly.fw) | готовый `Qq`-образ (49 520 байт, записан в слот A в G2) |
| [`stage1-readonly-failsafe.fw`](stage1-readonly-failsafe.fw) | та же сборка после fail-safe правки (49 552 байта, sha256 `d54617a4…`) |

Сборка включается флагом `MIBAND6_STAGE1_DIAG=ON` (в
`firmware/app/CMakeLists.txt`), режим — `MODE=stage1` в
`scripts/build-firmware.sh`. Ядро stage-1 берётся из
`experiments/2026-11-30-decompressor-overflow/qspi_stage1.c`, так что
тестируется тот же код, что и в 78 хостовых проверках.

## Воспроизведение

```sh
cd experiments/2026-12-02-stage1-image
./build.sh
```

`build.sh` делает две вещи: собирает и запускает хостовый тест, затем
`MODE=stage1 WRAP=1 scripts/build-firmware.sh`, который заканчивается
`dfu check-boot`.

## Хостовый тест

```
1. live Pp: active = update = slot B
  PASS: report ok
  PASS: stock is B
  PASS: custom is A
  PASS: no write or erase attempt
  PASS: flash unchanged

2. pending update: the custom boot attempt cannot be counted
  PASS: report ok
  PASS: counter sector erase attempted
  PASS: program not reached
  PASS: flash unchanged

3. install is refused without a write path
  PASS: install returns IO
  PASS: counter sector erase attempted
  PASS: flash unchanged

4. commit is refused without the CMAC backup
  PASS: commit returns NO_BACKUP
  PASS: flash unchanged

5. invalid Pp falls back to stock
  PASS: report reports invalid Pp
  PASS: flash unchanged

PASS: 0 failure(s)
```

Каждый сценарий сравнивает весь 7-МиБ RAM-образ до и после вызова: ни
одного изменённого байта.

## Собранный образ

```
wrote /tmp/miband6-build/miband6-stage1/zephyr.fw: 49520 bytes,
      payload 48496, crc32 0xa1444846, version 0.1.0.0
model:  base-0
stack:  0x20003598
entry:  0x00002665

ok container Qq image header
ok payload / crc32 / slot / vectors / stack / entry / thumb
boot contract: PASS
```

sha256 `67ec7dc61200944276e09e319bc2cc973d9c8e3aa5b355b5fd804d1050fd5c0c`.

(Полный CRC32 файла `.fw` — `0x6121323b`; `0xa1444846` — CRC32
полезной нагрузки, который печатает сборка.)

### Fail-safe rebuild (2026-12-02, offline)

После исправления boot manager (`stage1_boot_decide` больше не прыгает в
custom, если запись счётчика попыток не подтверждена) тот же исходник
собирается в 49 552 байта, payload 48 528, payload CRC32 `0xC7ABED2A`,
entry `0x26ad`, sha256 `d54617a4…`; файл сохранён как
`stage1-readonly-failsafe.fw`, `check-boot` PASS. В G2b (2026-12-02)
именно эта сборка записана в слот A: 13 секторов, полный read-back
совпал, контрольный G0 — 17/17 PASS. Файл `stage1-readonly.fw` остаётся
историческим артефактом первой записи G2; он read-only и больше не
лежит на браслете.

## Write-capable вариант (не для живой записи)

`MODE=stage1 STAGE1_WRITE=1` добавляет в тот же образ `qspi_hal.c` и
`qspi_hal_board.c`. Это **не** включает запись: `diag_program`/`diag_erase`
по-прежнему отказывают, пока не вызван `stage1_diag_arm(1)`, а `main()`
этого не делает. В read-only сборке `stage1_diag_write_capable() == 0` и
`stage1_diag_arm(1)` возвращает `-1`.

Хостовый тест [`../2026-12-02-qspi-write/stage1_write_test.c`](../2026-12-02-qspi-write/stage1_write_test.c)
проверяет оба замка и полный `install → 3 попытки → rollback` через
реальный драйвер: 38 проверок PASS, включая read-only probe SR2. В write-образе все функции
`qspi_hal.c`, `qspi_critical.c` и обёртки `qspi_board_program/erase`
лежат в `.ramfunc` (`0x20000200..0x20000ae0`), поэтому переживают
выключение XIP. Окно дополнительно закрыто RAM-таблицей векторов и
заглушкой для NMI/HardFault — см.
[`../2026-12-02-qspi-write/IRQ-AUDIT.md`](../2026-12-02-qspi-write/IRQ-AUDIT.md).

Символы в образе: `stage1_diag_report`, `stage1_resolve_slots`,
`stage1_pp_read`, `stage1_boot_decide` — код действительно слинкован, а не
выброшен линкером.

## Что образ делает на старте

1. Печатает баннер диагностики.
2. `stage1_init` + `stage1_resolve_slots`: читает `Pp` через `0x36000000`,
   выставляет `stock = 0x400000` (слот B), `custom = 0x2000` (слот A).
3. Печатает `active`, `update`, выбранное действие (`stock`/`custom`) и
   число отказов записи.
4. Дальше работает обычный heartbeat. Никаких переходов в кастомный слот
   и никаких записей.

## Ограничения

- Образ **не устанавливался**: у него нет подписи Huami, а DFU её
  проверяет. 2026-12-02 (G2b) в неактивный слот A записана fail-safe
  сборка через RAM-оболочку (13 секторов, read-back, полное совпадение),
  но `Pp` по-прежнему указывает на стоковый слот B, поэтому образ не
  загружается ([`G2B-REPORT.md`](../2026-12-02-qspi-read/G2B-REPORT.md)).
- Загрузка на реальном браслете не проверялась; `check-boot` подтверждает
  только контракт `Qq`/base-0.
- Это диагностика, а не финальный stage-1. Настоящий chainloader собран
  отдельно и оффлайн:
  [`2026-12-02-stage1-chainload`](../2026-12-02-stage1-chainload/README.md)
  (проверка ОС, копия factory-CMAC, счётчик, трамплин). Живая проверка
  драйвера записи по-прежнему не сделана.
- Fail-safe поведение `stage1_boot_decide` уже исправлено: без
  подтверждённой записи счётчика образ не прыгает в custom, а
  откатывается на сток (см. `QSPI-STAGE1.md`, инвариант 8).

## Правка ядра stage-1

`qspi_stage1.c` получил общий статический секторный буфер: раньше каждая
из пяти функций держала `uint8_t img[0x1000]` на стеке, что не влезает в
2-КиБ главный стек Zephyr. Буфер один, потому что boot manager
однопоточный; это отмечено в коде. Все 78 хостовых проверок после
правки проходят.
