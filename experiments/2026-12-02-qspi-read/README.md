# Stage-1: read-only QSPI dump (2026-12-02)

Цель этапа — прочитать `Pp` и стоковый слот **без единой записи во flash**,
не разбирая браслет и не перезагружая его. Это первый шаг плана установки:
пока не известно, где лежит заводской образ и какие у него burst/config
байты, писать `Pp` нельзя.

Живые прогоны ниже сделаны предыдущей сборкой в 494 байта; текущая
490-байтовая отличается удалением одной лишней инструкции и проходит те же
8 офлайн-сценариев.

Итог: чтение работает, `Pp` прочитан и проверен по CRC, стоковый слот
опознан как **слот B (`0x400000`)**, а его содержимое совпадает с
официальным `PANGU_L_1.0.6.20.fw` по CRC-32 всего образа и по первым
16 КиБ, сверенным побайтно.

## Метод

1. Уже проверенный переполнением `0x0032`/subcmd 7 span ставит в `CH+0x120`
   фейковую таблицу команд из `BUF`; `[0]` указывает на `dump_shell.bin`,
   `[4]` — на штатный `0x132e5`, чтобы ответный путь продолжал работать.
2. `dump_shell.bin` (490 байт, позиционно-независимый) читает **uncached
   QSPI alias** `0x36000000 + offset` — тот же, которым пользуется штатная
   прошивка (`0xd1a48`). Регистры QSPI не трогаются, XIP не
   приостанавливается, запись не выполняется.
3. Ответ собирается штатным билдером `0x516e0` и уходит обычным
   BLE-уведомлением `0x0032`: `"M6D1" + addr(u32) + data`.
4. Кадры без магии `M6` уходят в настоящий гейт `0x132a4`, поэтому
   перехват не ослабляет проверку токена для остальных команд.

Запросы (9 байт данных, помещаются в один чанк при MTU 23):

| Запрос | Смысл | Ответ |
|---|---|---|
| `M6D` + addr(u32) + len(u16) | читать flash | `M6D1` + addr + data |
| `M6V` + addr(u32) + 0 | CRC-32 диапазона `addr..addr+0x231644` | `M6C1` + addr + crc |
| `M6S` + 6 нулей | вернуть настоящую таблицу `0x2000dc38` | обычный `02 01` |

Предохранители в шеллкоде: `len` зажимается до 1016 байт (буфер ответа),
`addr >= 0x2000000` отклоняется, конец запроса зажимается по границе
32 МиБ, `addr+len` не выходит за flash.

## Файлы

| Файл | Что это |
|---|---|
| [`dump_shell.S`](dump_shell.S) | исходник гейта, сборка `arm-zephyr-eabi-as` |
| [`dump_shell.bin`](dump_shell.bin) | 490-байтовый blob, кладётся в `BUF+0x000` |
| [`poc_dump.py`](poc_dump.py) | офлайн-модель на Unicorn, 8 сценариев |
| [`live_dump.py`](live_dump.py) | живой раннер: `install/read/header/dump/verify/restore` |
| [`ram_shell.S`](ram_shell.S) / [`ram_shell.bin`](ram_shell.bin) | 312-байтовый гейт чтения SRAM (`M6R`) |
| [`ram_dump.py`](ram_dump.py) | живой раннер `install/probe/dump/restore` для SRAM |
| [`upload_shell.S`](upload_shell.S) | 312-байтовый гейт загрузки SRAM (`M6B`/`W`, 8 Б за запрос), окно `0x20060000..0x20070000` |
| [`live_ramboot.py`](live_ramboot.py) | RAM-rehearsal ОС: `plan/install/upload/verify/boot/restore` |
| [`qspic-ctx-2026-12-03.bin`](qspic-ctx-2026-12-03.bin) | дамп `0x20004AE8..0x20004BE8`, 256 Б |
| [`ram-low-2026-12-03.bin`](ram-low-2026-12-03.bin) | дамп `0x20000000..0x20000800`, 2 КБ |
| [`test_qspic_ctx.py`](test_qspic_ctx.py) | 17 проверок по этим дампам |
| [`qspi_probe_shell.S`](qspi_probe_shell.S) / [`.bin`](qspi_probe_shell.bin) | self-contained read-only probe (`M6P`, 346 Б) |
| [`qspi_probe_live.py`](qspi_probe_live.py) | живой раннер G0b: install → `M6P` → restore |
| [`test_qspi_probe_shell.py`](test_qspi_probe_shell.py) | Unicorn-тест оболочки, 39 PASS |
| [`qspi-probe-report.md`](qspi-probe-report.md) | результат живого G0b (PASS) |

Офлайн-прогон:

```sh
python3 poc_dump.py /tmp/opencode/payload.bin
# PASS: dump shellcode behaves as designed (8 cases)
```

Живой прогон (каждый шаг с `--execute`; установка требует явного
`--i-understand-ram-write`):

```sh
python3 live_dump.py --stage install --no-auth --mtu 23 --execute \
    --i-understand-ram-write
python3 live_dump.py --stage header  --no-auth --mtu 23 --execute
python3 live_dump.py --stage verify  --no-auth --mtu 23 --execute \
    --addr 0x400000 --file /tmp/opencode/PANGU_L_1.0.6.20.fw
python3 live_dump.py --stage dump    --no-auth --mtu 23 --execute \
    --addr 0x400000 --length 0x4000 --out /tmp/opencode/slotB-head.bin
python3 live_dump.py --stage restore --no-auth --mtu 23 --execute
```

## Результаты

### `Pp` (обе копии, `0x0` и `0x1000`)

```
5070 0000 4000 0000 4000 eb00 20a8 6600 0000 aa11 0300 3102 07ad e9
```

Запись занимает 27 байт (`0x1B`): 2+4+4+4+4+2+2+3+2; CRC — последние два.

| Поле | Значение |
|---|---|
| `active` (`+0x2`) | `0x00400000` — слот B |
| `update` (`+0x6`) | `0x00400000` — слот B |
| `burstcmda` (`+0xA`) | `0xA82000EB` |
| `burstcmdb` (`+0xE`) | `0x00000066` |
| config type (`+0x12`) | `0xAA11` (big-endian bytes `AA 11`) |
| config length (`+0x14`) | 3 |
| config bytes (`+0x16`) | `31 02 07` |
| CRC16/XMODEM (`+0x19`) | `0xE9AD` — совпадает в обеих копиях |

Сырой дамп: `/tmp/opencode/product-header-0x0-0x2000.bin` (8192 байта,
sha256 `31bcf87b…`).

Важно: `burstcmda` живого браслета — `0xA82000EB`, а не `0xA8A500EB` из
профиля утилиты. Значит `Pp` нельзя синтезировать: его надо читать,
менять только `active`/`update` и пересчитывать CRC, сохраняя burst/config.

### Что лежит в слотах

| Слот | Содержимое |
|---|---|
| B (`0x400000`) | официальный `1.0.6.20`: `Qq`, размер `0x231644` (2 299 460), IVT `0x400`, CRC32 `0x60A76F66` |
| A (`0x2000`) | после **G2b** (2026-12-02) — fail-safe образ `stage1-readonly-failsafe.fw`: `Qq`, 49 552 Б, payload CRC32 `0xC7ABED2A`, sha256 `d54617a4…`. До G2 здесь был `.res`-стейджинг (`NERES;`), его копия — `g2-slotA-before-original-res.bin`; копия состояния перед G2b — `g2-b-slotA-before.bin` |

CRC32 устройства по всему диапазону `0x400000..0x631644` равен CRC32
хост-файла `PANGU_L_1.0.6.20.fw` (`0x60A76F66`); размер файла совпадает с
полем размера, а первые 16 КиБ сверены побайтно. То есть стоковый слот
содержит ровно официальный файл.

Копия `Pp` в `0x1000` и копия в `0x0` идентичны и обе проходят CRC —
запасной вариант на случай сбоя при будущей записи есть.

### Хвост слота B

Прочитан отдельно (`0x631644..0x6FE000`): сразу за образом идут `0x9BC`
байт `FF` (хвост последнего стёртого 4-КиБ сектора), затем
`0x632000..0x6B8CC6` — ровно `PANGU_L_59.res[0x232000:0x2B8CC6]`, а дальше
до конца слота снова `FF`.

Это остаток прошлого ресурсного стейджинга: `.res` писали в слот B, когда
он был неактивен, а последующая прошивка официального образа перезаписала
голову стейджинга и стёрла сектор до `0x632000`. В хвосте нет ни
CMAC-блоба, ни второго образа: CMAC лежит внутри `Qq` (payload
`0x15260C`), а не в свободной части слота.

### Побочные эффекты и восстановление

* Запись во flash: **нет**. Шеллкод вызывает только `memcpy` из окна
  `0x36000000` и штатный билдер ответа.
* `M6S` вернул `CH+0x120 = 0x2000dc38`; живая проба `value=0` после этого
  даёт `02 01`, `dfu preflight` — `ready`.
* Как и после любого `exec`, запись `0x0082` (2021-auth) потеряна до
  перезагрузки; для чтения это не мешало, токены `0x0032` переживают
  disconnect.
* Перехват живёт только в RAM; ребут его снимает и без `M6S`.

## Что это меняет в плане установки

1. **Stock = слот B (`0x400000`), custom = слот A (`0x2000`).** На этом
   браслете порядок обратный тестовым константам. Загрузчик обязан звать
   `stage1_resolve_slots()` после `stage1_init()`.
2. `stage1_pp_write()` больше не собирает `Pp` с нуля: он читает живую
   копию, меняет два поля и пишет целый сектор backup-first. Иначе потерялись
   бы `burstcmda/burstcmdb` и `31 02 07`, и ROM мог бы не поднять QSPI.
3. Слот A теперь содержит fail-safe образ stage-1 (`Qq`, записан G2b). Но
   это **read-only** образ: его собственный QSPI-HAL проверен только моделью
   и Unicorn. Перед коммитом `active = A` нужен загрузочный образ с
   проверенным драйвером; иначе ROM стартует код, который может упасть.
4. Полный дамп слота теперь не обязателен: хвост опознан как остаток
   `.res`, а сам образ подтверждён CRC. Для страховки перед первой записью
   достаточно хранить официальный `.fw`, который совпадает с содержимым
   образа.

Обновлённые файлы: `experiments/2026-11-30-decompressor-overflow/qspi_stage1.{c,h}`
(`stage1_resolve_slots`, сохранение burst/config, отказ создавать `Pp` с
нуля) и `qspi_stage1_test.c` — 12 сценариев, **78 проверок PASS**.
Документация: `QSPI-STAGE1.md`, `AUDIT.md` §AD, `STATUS.md`.

## G0: безопасное чтение перед первой записью

[`g0_read.py`](g0_read.py) — оркестратор read-only проверки живого состояния
через уже доказанный alias-примитив (`0x36000000`). Единственная запись в
RAM — тот же overflow, что ставит читающую заглушку; **никаких записей во
flash, никакого manual mode, никакого JEDEC, никакого DFU и перезагрузки**.

Шаги: установка заглушки → `Pp` (обе копии, побайтно + разбор) → голова
слота A (`NERES;` до G2, `Qq`-образ после) → голова слота B (`Qq`) → CRC32 стока на устройстве
(`0x60A76F66`, без перекачки 2.3 МиБ) → якоря хвоста против дампа
2026-12-02 и среза `PANGU_L_59.res` → восстановление настоящей vtable и
проба `02 01`. Отчёт пишется в `g0-report.json` / `g0-report.md`.

Запуск только после разрешения владельца (G0):

```sh
python3 g0_read.py                                   # dry run, ничего не шлёт
python3 g0_read.py --execute --i-understand-ram-write --no-auth
```

**Результат живого прогона 2026-12-02:** 16 проверок PASS, 0 проблем
(`g0-report.md`). Свежий ECDH-auth в этот раз вернул
`unexpected auth response: None` — браслет проигнорировал запрос; сработал
сохранённый токен `0x0032`, поэтому использован `--no-auth`. Если токен
когда-нибудь перестанет действовать (reboot), сначала нужно добиться
успешного `client.authenticate()` (браслет разбудить, телефон не
подключать).

[`g0_offline_test.py`](g0_offline_test.py) — офлайн-проверка самих ожиданий
против сохранённых эталонов (26 проверок PASS), включая обнаружение одного
перевёрнутого бита. Железо не трогает.

JEDEC ID (`0x9F`) требует manual mode и в G0 **не входит**; см.
[`../2026-12-02-qspi-write/LIVE-PLAN.md`](../2026-12-02-qspi-write/LIVE-PLAN.md).

## G1: первая живая запись (выполнено 2026-12-02)

[`g1_write.py`](g1_write.py) — две стадии, каждая со своим разрешением.
`audit` (read-only) снимает RAM-рутины стокового апдейтера и сверяет
`R`-чтение с alias; `write` стирает и пишет **только** сектор
`0x002FE000` слота A.

Запись идёт не собственным драйвером, а **стоковыми обёртками**
`0xd1a22` (erase) и `0xd19f0` (program) — тем же кодом, что использует
официальный DFU. Перед записью их RAM-рутины сняты дампом
(`g1-ram.bin`, 3072 байта) и дизассемблированы (`g1-ram.asm`):
подтверждены `PRIMASK`, снятие `AUTO_MD`, выбор команды из живой таблицы
устройства и возврат auto mode.

Оболочки: [`audit_shell.S`](audit_shell.S) / [`write_shell.S`](write_shell.S),
31 проверка парсинга/стека/interlock под Unicorn — [`test_shells.py`](test_shells.py),
сборка — [`build_shells.sh`](build_shells.sh). В write-оболочке адрес
зашит: стирание только `0x2FE000`, программирование — один байт в окне
`0x2FE000..+16`.

Результат: [`G1-REPORT.md`](G1-REPORT.md). Коротко: erase → `FF`,
16 байт `4731a55a…` записаны по одному и прочитаны обратно, повторный
erase → `FF`, vtable восстановлена. Сток не тронут, финальный G0 —
16/16 PASS, CRC32 стока `0x60A76F66`.

```sh
python3 g1_write.py --stage audit --execute --i-understand-ram-write --no-auth
python3 g1_write.py --stage write --execute --i-understand-flash-write \
    --i-understand-ram-write --no-auth
```

`write` отказывается работать без `g1-ram.bin`, то есть без
предварительного read-only аудита.

## G2: образ stage-1 в слоте A (выполнено 2026-12-02)

[`g2_write.py`](g2_write.py) пишет `stage1-readonly.fw` в слот A. Это
**неактивный** слот: `Pp.active = Pp.update = 0x400000`, поэтому ROM
по-прежнему грузит сток из слота B, а запись полностью обратима повторным
стиранием. `Pp` и слот B не трогаются.

Ограничение канала: диспетчер 2021 отдаёт заглушке только первый
9-байтовый фрейм, поэтому многофреймовые запросы бесполезны. Оболочка
[`bulk_shell.S`](bulk_shell.S) (594 Б) держит курсор в SRAM и принимает
один запрос за раз: `M6B` (arm, смещение), `M6E` (erase сектора),
`W` + 8 байт (program), `M6D` (read-back), `M6S` (restore). Окно жёстко
зашито: `0x2000..0xE170` (G2; в G2b окно расширено до `0xE190` под
49 552-байтовый образ), erase только по aligned-секторам внутри окна.

Проверки до живой записи:
`test_shells.py` — 60 проверок (включая no-reply пути),
`test_g2_sim.py` — полная оффлайн-симуляция всех 6190 запросов под
Unicorn: модельный слот A совпал с `.fw` байт в байт.

Живой прогон:

```sh
python3 g2_write.py --stage backup --execute --i-understand-ram-write --no-auth
python3 g2_write.py --stage write --execute --i-understand-ram-write \
    --i-understand-flash-write --no-auth
```

`backup` снимает `0x2000..0xE170` в `g2-slotA-before.bin`
(sha256 `17c45bce…`); `write` без этой копии не запускается. Запись идёт
по секторам: arm → erase → проверка `FF` → 512 блоков по 8 байт →
read-back всего сектора; несовпадение — повтор до трёх раз, затем abort.
Стоковые обёртки те же, что в G1.

Результат: [`G2-REPORT.md`](G2-REPORT.md) и машинный
[`g2-write-report.md`](g2-write-report.md) — 13/13 секторов
записаны и проверены, полный образ совпал с `.fw`
(sha256 `67ec7dc612009442…`), vtable восстановлена. Контрольный G0:
**17/17 PASS**, `Pp` CRC16 `0xE9AD`, CRC32 стока `0x60A76F66`, хвост
слота B не изменился.

## G2b: fail-safe образ в слоте A (выполнено 2026-12-02)

После правки boot manager тот же сценарий повторён с
`stage1-readonly-failsafe.fw` (49 552 Б). Окно `bulk_shell.S` расширено
до `0x2000..0xE190`, `IMG_SIZE = 49552`; это по-прежнему 13 секторов,
последний — 400 байт. Артефакты помечены тегом `b`, чтобы не затирать
доказательства G2:

```sh
python3 g2_write.py --stage backup --tag b --execute     --i-understand-ram-write --no-auth
python3 g2_write.py --stage write --tag b --execute     --i-understand-ram-write --i-understand-flash-write --no-auth
```

Live-копия перед записью — `g2-b-slotA-before.bin` (sha256
`d2dac936…`), она равна G2-образу плюс 32 байта `FF`. Результат: 13/13
секторов PASS, полный read-back совпал с `.fw`
(sha256 `d54617a496aeaed5…`), vtable восстановлена, контрольный G0 —
17/17 PASS. Отчёт: [`G2B-REPORT.md`](G2B-REPORT.md).

## G2c: read-only SRAM / QSPIC context (2026-12-03)

Из `g1-ram.bin` видно, что стоковый драйвер берёт параметры manual mode из
RAM `0x20004AE8`. `dump_shell` читает только flash-alias, поэтому для
этого региона сделан отдельный `ram_shell.bin` (312 Б): тот же перехват
`CH+0x120`, но `M6R` копирует из абсолютного адреса и принимает только
`0x20000000..0x20080000`. Ответ — `M6R1` + addr + data; `M6S`
по-прежнему возвращает настоящую таблицу.

С разрешения владельца выполнено только чтение:

```sh
python3 ram_dump.py --stage install --no-auth --execute --i-understand-ram-write
# overflow replies: 08 01
# install probe 0x20000000: 78 45 03 20 ...   (векторная таблица)

python3 ram_dump.py --stage dump --no-auth --execute \
    --addr 0x20004AE8 --length 0x100 --out /tmp/opencode/qspic-ctx.bin
python3 ram_dump.py --stage dump --no-auth --execute \
    --addr 0x20000000 --length 0x800 --out /tmp/opencode/ram-low.bin
python3 ram_dump.py --stage restore --no-auth --execute
# real gate after restore: OPEN
```

Дампы сохранены как `qspic-ctx-2026-12-03.bin` (sha256 `f61eb066…`) и
`ram-low-2026-12-03.bin` (sha256 `ac7e27e4…`). Флеш не писался.

Что видно:

- QSPIC-дескриптор `0x20004AE8`: `+0x12 = 1`, `+0x10 = 1` → сток шлёт
  ровно `0xFF 0xFF`.
- Тот же дескриптор задаёт команды записи: `+0x20 = 0x21` (erase),
  `+0x23 = 0x34` (quad page program), `+0x24 = 0x02`; `+0x16 = 0`
  выбирает ветку с `0x34`, поэтому драйвер теперь шлёт `0x34`, а не
  непроверенную `0x12`.
- QSPIC2/PSRAM-блок `+0x40`: `+0x12 = 0`, exit-последовательность не
  нужна.
- `0x20000644` — отправитель `0xFF`; `0x20000f70` — вход
  (`CTRLBUS = 1`, `CTRLMODE |= 0x3C`, затем `0xFF 0xFF`), `0x20001018`
  — выход (`CTRLBUS = 4`, `CTRLMODE &= ~0x0C`, затем AUTO).
- В нижних 2 КБ лежат реальные помощники `0x200004d8/0x508/0x5fc/0x644`.
  `test_qspic_ctx.py` проверяет и поля, и байты переходов, включая
  команды `0x21`/`0x34`: **17 PASS**.

Это позволило исправить HAL записи (IO2/IO3 и quad-выход); подробности —
в [`2026-12-02-qspi-write/README.md`](../2026-12-02-qspi-write/README.md).

## G0b: живой read-only probe QSPI (выполнено 2026-12-03)

С отдельного разрешения владельца выполнено первое живое упражнение
manual mode. `qspi_probe_shell.bin` (346 Б) ставится тем же перехватом
`CH+0x120`, что и `ram_shell`, и **не пишет во флеш**: он только снимает
`AUTO`, читает `0x9F`/`0x05`/`0x35`, снимает `CTRLMODE` и возвращает
исходный режим.

```sh
python3 qspi_probe_live.py --execute --i-understand-ram-write \
    --i-understand-qspi-probe --no-auth
```

Результат — **PASS, 0 problems**:

| Что | Значение |
|---|---|
| JEDEC (`0x9F`) | `EF 80 19` — **Winbond W25Q256JW, 32 МиБ, 1.8 В** |
| SR1 (`0x05`) | `0x00` — не busy, WEL снят, защита не включена |
| SR2 (`0x35`) | `0x02` — quad enable (QE) установлен |
| `CTRLMODE` до | `0x000025B3` (AUTO=1) |
| `CTRLMODE` в manual | `0x000025BE` (AUTO=0, биты `0x3C` выставлены) |
| `CTRLMODE` после | `0x000025B3` — восстановлен побайтно |
| PRIMASK на входе | `0` |
| Реальная vtable | восстановлена, gate отвечает `02 01` |

Это подтверждает на реальном железе ровно то, что не могли подтвердить
хост-модель и Unicorn: электрику QSPIC, реальную часть (`W25Q256JW`,
1.8 В) и корректный возврат XIP. `CTRLBUS` (`+0x00`) читать нельзя:
аппаратура возвращает `0` или stale-паттерн, и стоковый код его тоже
никогда не читает; поэтому в отчёте остался только `CTRLMODE`.

Файлы прогона: `qspi-probe-report.{json,md}`, `qspi-probe-raw.json`.
Первый прогон (с ошибочной проверкой `CTRLBUS`) сохранён как
`qspi-probe-report-run1.*`. Оболочка: `qspi_probe_shell.S/.bin`,
sha256 `2a5ea0ea…`; офлайн-тест — `test_qspi_probe_shell.py`
(**39 PASS**), живой запуск — `qspi_probe_live.py`.

Та же последовательность (`FF 9F 05 35`, `CTRLMODE 0x25B3 -> 0x25BE ->
0x25B3`) перенесена в компилируемый `qspi_board_probe()` и
`stage1_diag_qspi_probe()`; 2026-12-03 она прогнана офлайн под Unicorn на
реальном `.ramfunc` с живыми значениями — **73 проверки PASS**, ноль
записи. На железе по-прежнему запускалась только оболочка; C-путь live
не проверялся.

## RAM-rehearsal ОС (`M6W`, 2026-12-03)

Следующий безопасный шаг — не запись, а загрузка настоящей ОС в SRAM.
[`upload_shell.S`](upload_shell.S) добавляет `M6B`/`W`: диспетчер
отдаёт гейту только первый 9-байтовый кадр, поэтому `M6B` ставит
курсор в `0x20060000 + offset`, а `W` пишет 8 байт. Разрешено только
окно `0x20060000..0x20070000`. `live_ramboot.py` собирает
RAM-линкованную ОС, ставит шелл через тот же overflow, шлёт 2121 блок
по 8 Б, проверяет окно через `M6R` (с ремонтом различающихся блоков) и
запускает [`ramboot.S`](../2026-12-02-stage1-chainload/ramboot.S)
с `RAMBOOT_ADDR=0x20060000`.

Flash, `Pp`, слоты A/B и счётчики не адресуются; при сбое ОС делает
`SYSRESETREQ`, при зависании — watchdog. Офлайн: 24 проверки шелла в
`test_shells.py` и 17 проверок сквозной цепочки в
`test_full_boot.py` §2d (upload → readback → boot → advertising, `Pp` и
счётчики не тронуты). Живой запуск требует отдельного решения владельца:

```sh
python3 live_ramboot.py --stage plan
python3 live_ramboot.py --stage all --no-auth --execute \
    --i-understand-ram-write
```

Дальше — **стоп**. G3 (`Pp.update = A`) и G4 (`Pp.active = A`) не
делались: без загрузочного образа с проверенным QSPI-HAL и без
подтверждённой копии CMAC они рискуют bootloop. Следующая живая запись
или загрузка требуют отдельного разрешения.
