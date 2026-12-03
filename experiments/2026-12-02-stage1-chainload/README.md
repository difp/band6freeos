# Stage-1 chainloader boot image (2026-12-02)

Оффлайн-сборка настоящего загрузочного stage-1: ROM входит в него из
кастомного слота, он проверяет ОС и factory-CMAC в нетронутом стоковом
слоте, считает попытку загрузки, копирует CMAC-блоб в CMAC code RAM и
передаёт управление ОС. **2026-12-03: сам stage-1 записан в неактивный
слот A (G2c) с полным read-back, но не загружался.** ОС по `+0x20000` и
секторы счётчика в слот A не писались, поэтому слот пока не является
полным загрузочным. `Pp` указывает на сток B, ребута не было. Отчёт:
[`../../experiments/2026-12-02-qspi-read/G2C-REPORT.md`](../2026-12-02-qspi-read/G2C-REPORT.md).

## Раскладка

```
custom slot A (0x002000 .. 0x300000), slot_size 0x2FE000
  0x002000  stage-1 (этот образ, Qq, ~52 KB)
  0x022000  OS image (Qq, payload +0x400, max 0x2DBC00)
  0x2FE000  boot counter sector B
  0x2FF000  boot counter sector A
```

В целевой конфигурации `Pp.active` остаётся на стоковом слоте B
(`0x400000`), а `Pp.update` указывает на A; тогда ROM грузит A, то есть
stage-1. Сейчас `Pp.update` ещё равен B, поэтому ROM грузит сток.
Stage-1 не стирает и не программирует сток: он только читает оттуда
CMAC-блоб.

ОС линкуется не в 0, а в QSPI-alias: контейнер `0x022000` → alias
`0x16022000`, payload `0x022400` → `0x16022400`. Векторная таблица ОС
лежит по `0x16022400`, `VTOR` выставляется туда.

## Контракт ОС

ОС — обычный `Qq`-контейнер по адресу `custom_base + 0x20000`:

| Поле | Требование |
|---|---|
| magic | `Qq` |
| payload size | ≥ 8, ≤ `0x2DBC00`, конец до секторов счётчика |
| payload CRC32 | совпадает с полем заголовка (zlib/ISO-HDLC) |
| initial SP | `0x20000000..0x20080000`, выровнен на 8, вне `0x20035400..0x20050BFF` (CMAC code RAM) |
| reset | Thumb-адрес внутри payload, в alias-диапазоне |

Stage-1 передаёт ОС указатель на `struct stage1_handoff` в `r0`:

| Смещение | Поле | Значение |
|---|---|---|
| `0x00` | magic | `0x48314253` (`"SB1H"`) |
| `0x04` | version | `1` |
| `0x08` | stock_base | `0x00400000` |
| `0x0C` | custom_base | `0x00002000` |
| `0x10` | os_base | `0x00022000` |
| `0x14` | os_payload | `0x00022400` |
| `0x18` | os_vtor | `0x16022400` |
| `0x1C` | os_size | payload size |
| `0x20` | os_sp | initial SP |
| `0x24` | os_reset | reset handler |
| `0x28` | cmac_src | `0x00552A0C` (stock + 0x400 + 0x15260C) |
| `0x2C` | cmac_size | `0x00016618` |
| `0x30` | cmac_load | `0x20035400` |
| `0x34` | attempts | счётчик после bump |
| `0x38` | counter_a | `0x002FF000` |
| `0x3C` | counter_b | `0x002FE000` |
| `0x40` | reserved[2] | 0 (struct is 72 bytes) |

После успешной инициализации ОС обязана обнулить счётчик: записать в
следующий сектор запись `BC01 | seq+1 | 0 | CRC16` (та же A/B-схема, что
в `qspi_stage1.c`). Пока счётчик не обнулён, stage-1 считает загрузки
неудачными и после трёх попыток вернёт `Pp.update = Pp.active`.

«Успешная инициализация» в скелете означает: handoff валиден **и**
factory-CMAC поднялся (`cmac_boot()` вернул 0). Если радио не поднялось,
`stage1_os_mark_healthy()` не вызывается, счётчик сохраняет попытку и
stage-1 откатится на сток.

## Что делает образ

1. `stage1_init` + `stage1_resolve_slots`: читает `Pp` через alias
   `0x36000000`, получает stock = B, custom = A.
2. `stage1_cmac_source_info`: проверяет векторную таблицу блоба в стоке.
3. `stage1_os_inspect`: проверяет `Qq`, размер, CRC32 и векторы ОС.
4. `stage1_boot_decide`: считает попытку; при трёх неудачах или
   невозможности записать счётчик откатывает `Pp.update` на сток.
5. При `BOOT_CUSTOM`: копирует `0x16618` байт CMAC в `0x20035400`.
6. Заполняет handoff, выключает MPU/SysTick, маскирует IRQ, ставит
   `VTOR`/`MSP` и прыгает в ОС.

## Проверки

```sh
CC=/home/ordin/.cargo/bin/cc ./build.sh
```

| Набор | Результат |
|---|---|
| [`stage1_boot_test.c`](stage1_boot_test.c) | **64 проверки PASS** на 32-МиБ модели |
| [`test_stage1_jump.py`](test_stage1_jump.py) | **16 проверок PASS** под Unicorn |
| [`test_full_boot.py`](test_full_boot.py) | **119 проверок PASS**: полный путь до C-ОС, включая CMAC, NVMS, BLE bring-up и реальный дамп |
| [`ble_hci_test.c`](ble_hci_test.c) | **304 проверки PASS**: H:4-разбор, bring-up, advertising, scanning, extended advertising и LE Meta против статического и динамического CMAC-пира, маршрутизация ACL и disconnect |
| [`ble_att_test.c`](ble_att_test.c) | **70 проверок PASS**: ATT-кодек, L2CAP-пересборка, GATT-обнаружение, чтение/запись и уведомления |
| [`ble_gatts_test.c`](ble_gatts_test.c) | **96 проверок PASS**: сервер ATT, discovery, MTU, чтение/запись, CCCD, notify/indicate, фрагменты и ошибки |
| [`ble_dfu_test.c`](ble_dfu_test.c) | **95 проверок PASS**: CRC-32, transfer state machine, границы, ошибки, notify и MTU 185 |
| [`nvms_record_test.c`](../2026-12-03-nvms/nvms_record_test.c) | **84 проверки PASS**: record map и stock-fallback |
| [`test_live_dump.py`](../2026-12-03-nvms/test_live_dump.py) | **12 проверок PASS**: живой дамп раздела 2 |
| [`test_slot_image.py`](test_slot_image.py) | **26 проверок PASS**: сборка/проверка слота A |
| `check_ram_ivt.py` | **9 проверок PASS** (RAM-таблица векторов и заглушка) |

`build.sh` целиком — **895 проверок PASS, 0 FAIL** (911 с проверкой
карты NVMS, когда доступен `payload.bin`).

Хостовый тест покрывает: валидный план и handoff, битый magic/CRC,
чётный reset, SP вне SRAM, слишком большой payload, отсутствующий CMAC,
три попытки → rollback, отказ записи счётчика → rollback, побайтовую
копию CMAC, отказ маленького буфера и no-op повторного rollback.

Unicorn-тест гоняет **реальный** `stage1_jump.S` против синтетической ОС:
проверяются marker, переданный `r0`, `VTOR`, `MSP`, `PRIMASK`, выключение
MPU и SysTick.

Полный путь [`test_full_boot.py`](test_full_boot.py) собирает C-ОС
([`os_skeleton.c`](os_skeleton.c) + [`os_startup.S`](os_startup.S)),
слинкованную в `0x16022400`, кладёт её в `Qq` на `A+0x20000`, прогоняет
реальный C-план stage-1 на 32-МиБ модели, копирует CMAC и выполняет
трамплин под Unicorn. C-ОС получает handoff, поднимает factory-CMAC
реальным `cmac_boot()` из [`2026-11-28-cmac`](../2026-11-28-cmac/README.md)
и только после этого вызывает `stage1_os_mark_healthy()`. Проверяются:

- `CMI_CODE_BASE/DATA_BASE/SHARED_BASE/END`, флаг параметров, шесть
  калибровок `0x07/0x40..0x44` из настоящего record-мапа раздела 2
  (см. [`2026-12-03-nvms`](../2026-12-03-nvms/README.md)), фиксированные
  поля `0x0106`, записанный TRNG seed;
- `cmac_post_boot()`: две очереди CMI в `shared+0x20/+0x24`, флаг записи
  `0x11` в `shared+0x00` и `flag_notify` с инвертированным значением;
- маркер `0x600DC0DE`, `VTOR`, `MSP`, `PRIMASK`, handoff в `r0`;
- `counter A` сохраняет attempt, `counter B` получает `seq=2, count=0`
  с валидным CRC;
- отдельный сценарий «CMI завис»: `cmac_boot` возвращает `-2`,
  `mark_healthy` не вызывается, маркер — `0xDEADBEEF`, счётчик B остаётся
  стёртым. Это и есть fail-safe: мёртвое радио не объявляет образ здоровым;
- незакоммиченная запись `0x07` (флаг не ноль) → стоковый fallback `0x32`,
  остальные записи продолжают читаться;
- стёртый раздел → `0x32` и дефолты образа, но загрузка всё равно
  считается здоровой;
- стёртая запись `0x11` → очереди публикуются, флаг и `flag_notify` не
  трогаются, образ здоровый;
- **реальный дамп 2026-12-03** (`ble_platform-2026-12-03.bin`): калибровки
  и `0x11` на этом браслете стёрты, поэтому ОС штатно идёт на `0x32` и
  дефолты образа, а образ всё равно объявляется здоровым.

CMAC-регистры и CMI-рукопожатие моделируются в Unicorn. Записи читаются
настоящим MIT-ридером; сценарий 9 использует реальный 4-КБ дамп раздела 2,
остальные — синтетические образы с теми же смещениями/длинами.

## BLE bring-up над CMI (2026-12-03, offline)

В образ добавлен первый потребитель CMI для будущей ОС —
[`ble_hci.c`](ble_hci.c). Он отправляет стандартные HCI-команды в стоковом
конверте host→CMAC и разбирает поток CMAC→host как обычные H:4 пакеты:

```text
host → CMAC:  05 | a0=0x0805 | a1=conn | a2=opcode | len | params
CMAC → host:  04 | event | plen | params        (H:4 event)
              02 | handle | len | data           (H:4 ACL)
```

Это важная поправка к прежней модели: вендорный конверт `05 ...`
используется только в направлении host→CMAC. Разбор `0x1d86` показывает,
что CMAC сам добавляет перед событием байт `0x04`, а перед ACL — `0x02`,
то есть выдаёт стандартный H:4-поток. Кольцо остаётся байтовым, поэтому
добавлен `cmi_stream_t`: он собирает пакет по типу, длине заголовка и
длине payload, включая заворот на границе 504 байт.

Состояния bring-up: `IDLE → WAIT_RESET → WAIT_VERSION → WAIT_ADDR →
READY`. Команды: `0x0C03` Reset, `0x1001` Read Local Version, `0x1405`
Read BD_ADDR. Ошибка статуса, неизвестный тип пакета, слишком короткий
ответ или тишина дольше `max_polls` переводят модуль в `ERROR`.

После `READY` вызывается `ble_hci_advertise()`. Она последовательно шлёт
стандартные LE-команды, дожидаясь Command Complete по opcode:

```text
0x2001 LE Set Event Mask            8 байт, маска 0x1f
0x2005 LE Set Random Address        6 байт, прочитанный BD_ADDR
0x2006 LE Set Advertising Parameters 16 байт (15 + reserved, как сток)
0x2008 LE Set Advertising Data      32 байта (len + 31)
0x2009 LE Set Scan Response Data    32 байта
0x200A LE Set Advertising Enable    1 байт
```

Параметры: интервал 100 мс, `ADV_IND`, random address, все три канала,
открытый фильтр. 16-й байт `0x2006` — резервный: стоковый вызов
`0x13d880` тоже передаёт 16 байт, хотя структура Bluetooth занимает 15.
После `0x200A` состояние `ADVERTISING`; модуль продолжает разбирать
`0x3E` LE Meta:

- `0x02` Advertising Report — сохраняются тип, адрес, данные и RSSI;
- `0x01` Connection Complete — handle, роль, адрес и параметры
  соединения; успешный статус переводит в `CONNECTED`.

Дополнительно реализованы:

```text
ble_hci_probe_caps()    LE Read Features 0x2003 + LE Read Buffer 0x2002
ble_hci_scan()          0x200B scan parameters, 0x200C scan enable
ble_hci_stop_scan()     0x200C/0x2042 disable
ble_hci_ext_advertise() 0x2036/0x2037/0x2038/0x2039
ble_hci_ext_scan()      0x2041/0x2042
```

`ble_hci_probe_caps()` читает LE feature bits и размер LE ACL-буфера.
Бит 12 (`le_features[1] & 0x10`) — LE Extended Advertising; если бита
нет, `ble_hci_ext_advertise()`/`ble_hci_ext_scan()` возвращают `-2`.
Если контроллер вообще не знает `0x2002`/`0x2003`, проба не убивает
связь: `caps_valid = 0`, а `caps_status` хранит HCI-статус.

Legacy scan: активное/пассивное сканирование, интервал 100 мс, окно
50 мс, public own address, фильтр дублей по запросу. Extended scan:
один PHY (LE 1M), те же интервалы. Отчёты `0x3E/0x02` и `0x3E/0x0D`
складываются в общее поле; `scan_responses` считает ответы на scan
request (legacy type `0x04`, extended bit 3).

Extended advertising: свойства `0x0013` (connectable + scannable +
legacy PDU), пока данные и scan response ≤ 31 байта; при большем
payload включается extended PDU, который не может быть одновременно
connectable и scannable, поэтому остаётся только connectable плюс
«include TX power» (`0x0041`). Own address — public BD_ADDR: extended
set требует отдельной команды `0x2035` для random, а её поддержка
не проверена. Параметры — 25 байт, данные — 4 байта заголовка + payload.
После `0x2039` состояние `ADVERTISING` и `ext_adv = 1`; health gate
принимает оба варианта.

Обновления параметров соединения и передача данных пока не реализованы
на уровне HCI.

Стоит отметить: таблица из 18 записей по `0x14680` не содержит
`0x2001/0x2005/0x2006/0x2008/0x2009/0x200A`, но стоковый host их
реально отправляет (`hci_map.py`, 39 вызовов `a0=0x0805`). Значит, это
таблица команд со специальным обработчиком, а не полный набор: остальные
стандартные команды CMAC обрабатывает общим путём. Вывод сделан по
поведению стока; сам общий путь ещё не дизассемблирован.

[`ble_hci_test.c`](ble_hci_test.c) поднимает два кольца в памяти,
эмулирует CMAC-пира и проверяет:

- точные байты Reset и команды с параметрами;
- отложенную запись до снятия peer-resync и последующую отправку;
- полный путь Reset → Version → BD_ADDR → `READY`;
- событие, разорванное заворотом кольца;
- `Command Status 0x0f`, чужой opcode, ошибку статуса и таймаут;
- H:4 ACL проходит как данные и не разбирается как событие;
- отказ на неизвестный тип и короткий пакет;
- динамического пира: команда забирается из кольца, только когда весь
  кадр на месте, ответ пишется после чтения команды; вторая команда не
  ставится в очередь до ответа; событие, заворнутое на границе кольца,
  всё равно собирается;
- точные байты всех шести advertising-команд, включая 16-байтный
  `0x2006` и нулевое заполнение scan response;
- разбор LE Advertising Report и LE Connection Complete, переход
  `ADVERTISING → CONNECTED`;
- отказ на короткий LE Meta, не-LE событие и переполнение длины данных;
- пробу возможностей, включая контроллер без bit 12 и без команд
  `0x2002`/`0x2003`;
- точные байты scan parameters/enable, extended advertising и
  extended scan;
- legacy scan response, extended report, два отчёта в одном событии
  и отказ на смещение за границей события.

Модуль подключён к `os_main()` в [`os_skeleton.c`](os_skeleton.c):
ОС инициализирует C2S-кольцо **до** `cmac_boot()`, поднимает CMAC,
привязывается к обоим кольцам, включает advertising и объявляет образ
здоровым только после `ADVERTISING`. Если CMAC не ответил или не смог
включить advertising, счётчик A/B не сбрасывается и stage-1 откатится
на сток.

В [`test_full_boot.py`](test_full_boot.py) кольца S2C/C2S заполняются
готовыми H:4-событиями до запуска ОС: так моделируется пир, который уже
снял resync и ответил на команды. Проверяются состояние `ADVERTISING`,
нулевой статус и то, что при мёртвом CMAC BLE не доходит до advertising
(состояние `IDLE`).

В `ble_hci_test.c` есть два режима пира: статический (события лежат в
S2C заранее) и динамический (`peer_service()` читает вендорный кадр и
только потом пишет ответ). Динамический режим дополнительно проверяет
причинность, отсутствие второй команды в полёте и заворот.

Это **не** живая проверка: CMAC-образ не исполнялся. Следующий шаг —
живой прогон на DA14695 dev kit; на браслете — только после G3/G4.

## ATT/GATT поверх ACL (2026-12-03, offline)

[`ble_att.c`](ble_att.c) — ATT-клиент и минимальный GATT-обнаружитель.
Controller отдаёт H:4 ACL (`02 | handle | len | data`); модуль собирает
L2CAP PDU (длина + CID `0x0004`) и разбирает ATT.

Пересборка настоящая: первый фрагмент (`PB=0/2`) несёт заголовок L2CAP,
продолжение (`PB=1`) дописывается в буфер; проверяются смена handle,
сиротское продолжение и переполнение длины. HCI-события в общем кольце
пропускаются.

Поддержаны PDU:

```text
0x02/0x03  Exchange MTU                (по умолчанию 23, максимум 185)
0x04/0x05  Find Information
0x08/0x09  Read By Type
0x0A/0x0B  Read
0x10/0x11  Read By Group Type          (primary services 0x2800)
0x12/0x13  Write
0x1B/0x1D  Notification / Indication   (indication подтверждается 0x1E)
0x01       Error Response
```

`ble_gatt_start()` обменивается MTU, затем перечисляет primary services
и characteristics (`0x2803`), сохраняя handle, properties и UUID
(16- или 128-бит). Если ответ занял ровно MTU−1 байт, запрос повторяется
с `last_end + 1`; `ATTRIBUTE_NOT_FOUND` завершает диапазон. Ошибка MTU
не фатальна — остаётся MTU 23.

Отправка host→CMAC использует класс `0x0801`, `a1 = 0`,
`a2 = connection handle`, payload = L2CAP PDU. Это **единственное
недоказанное место**: в стоковом payload нет перехваченного ACL-передатчика,
и класс выведен из диспетчера ACL на стороне CMAC (`0x1db2`: `a2`
используется как handle, payload идёт без HCI-заголовка). Код изолирован
в `acl_send()`, чтобы его можно было исправить после живой проверки.

[`ble_att_test.c`](ble_att_test.c) поднимает два кольца, эмулирует
контроллер и ATT-сервер и проверяет точные байты MTU-запроса, сборку
из двух ACL-фрагментов, отказы (чужой CID, пустой PDU, сиротское
продолжение), полное обнаружение Heart Rate и Battery, чтение, запись,
Error Response, notification, Find Information, отказ MTU, постраничное
обнаружение сервисов и indication с подтверждением.

Это **не** живая проверка: ни CMAC, ни реальное соединение не
участвовали. Передача данных на браслете появится только после G3/G4.

## GATT-сервер и цикл соединения (2026-12-03, offline)

[`ble_gatts.c`](ble_gatts.c) — серверная сторона ATT поверх того же
CMI/ACL-пути. Таблица атрибутов собирается из компактного описания
сервисов, handle’ы назначаются по порядку с `0x0001`:

```text
service declaration 0x2800  (value = UUID сервиса)
  characteristic declaration 0x2803 (props, value handle, UUID)
  characteristic value
  CCCD 0x2902 (если есть notify/indicate)
```

Поддержаны Exchange MTU, Find Information, Find By Type Value,
Read By Type, Read By Group Type, Read, Read Blob, Write, Write Command,
Handle Value Confirmation; остальное получает ATT Error Response с
корректным кодом (`0x01`, `0x02`, `0x03`, `0x06`, `0x07`, `0x0A`, `0x0D`).
Ответы режутся по MTU, длинные значения читаются через Read Blob,
CCCD хранит подписку, notify/indicate учитывают её и MTU−3.

Одна важная деталь архитектуры: у HCI и ATT не может быть двух
независимых `cmi_stream`, иначе они вычитывают пакеты друг друга.
`ble_hci_poll()` теперь единственный владелец H:4-потока и отдаёт
ACL-пакеты через `ble_hci_set_acl_handler()`. Там же разбирается
Disconnect Complete (`0x05`): связь возвращается в `READY`, а ОС
перезапускает advertising.

В ОС добавлены три сервиса: GAP (`0x1800`, имя и appearance),
Device Information (`0x180A`, производитель/модель/прошивка) и
vendor-сервис `0x1234` с control point (write + read-back) и telemetry
(notify + indicate + CCCD). `os_main()` после health-gate входит в
`os_loop()`: поднимает сервер на Connection Complete, отдаёт ACL в
`ble_gatts_rx()`, зеркалит запись control point в telemetry-notification
и после disconnect снова включает advertising. Ошибка канала завершает
цикл и оставляет сброс watchdog’у.

[`ble_gatts_test.c`](ble_gatts_test.c) — 96 проверок: раскладка handle’ов,
MTU и clamping, все discovery-запросы (включая 128-битный UUID),
Read/Read Blob с усечением по MTU, запись с ответом и без, CCCD,
notification, indication + confirm, фрагментированный ACL, ошибки,
игнорирование чужого connection handle и очистка подписок при detach.
В [`ble_hci_test.c`](ble_hci_test.c) добавлены 20 проверок маршрутизации
ACL, Disconnect Complete, повторного advertising и отказа обработчика.

Это **не** живая проверка: сервер и цикл собраны и проверены только
на хосте/Unicorn. Pairing/encryption нет, поэтому все атрибуты открыты
любому подключившемуся центральному устройству.

## BLE-сервис передачи образа (2026-12-04, offline)

[`ble_dfu.c`](ble_dfu.c) / [`ble_dfu.h`](ble_dfu.h) — MIT-сервис
`0xFEE0`, который принимает образ по GATT и проверяет его CRC-32:

```text
0xFEE0  service
0xFEE1  control   write          BEGIN / END / ABORT
0xFEE2  data      write-no-rsp   последовательные байты образа
0xFEE3  status    read + notify  state, error, flags, offset, total, crc
```

`BEGIN` несёт `total(4 LE) | crc32(4 LE)`; CRC — обычный отражённый
CRC-32 (полином `0xEDB88320`, init/final `0xFFFFFFFF`). Байты `DATA`
добавляются в порядке прихода, `END` сверяет длину и CRC. Статус — 16
байт: `state, error, flags(verified/stored), dropped, offset, total,
running_crc`; ошибки различают длину, состояние, переполнение, CRC,
короткий образ, отказ sink и неизвестный opcode. `ABORT` возвращает
автомат в `ABORTED`, `BEGIN` разрешён повторно и сбрасывает смещение.

Граница безопасности проходит по sink: ядро передачи **никогда** не
касается flash, `Pp`, слотов и счётчиков. В ОС сейчас подключён
verify-only sink: полный образ принимается и проверяется по CRC, но не
сохраняется и не устанавливается; ёмкость ограничена 256 КиБ. RAM-sink
используется в тестах. Когда появится проверенный QSPI-драйвер, замена
sink на запись неактивного слота — единственное изменение протокола.

Сервис добавлен в ОС четвёртым; `os_loop()` отправляет status-notify
после `BEGIN`, каждого чанка и `END`. RAM-образ вырос с 12 487 до
13 203 байт и по-прежнему помещается в 14-КиБ окно; RAM-сборки теперь
собираются с `-Os`, потому что окно жёсткое.

[`ble_dfu_test.c`](ble_dfu_test.c) — **95 проверок**: векторы CRC-32,
раскладка handle’ов, полная передача в RAM, инкрементальный CRC, неверный
CRC, короткий образ, границы и переполнение, порядок/рестарт, `ABORT`,
отказ sink, ошибки control point, verify-only sink, notify + CCCD,
MTU 185 с чанками по 181 байту и терминальное состояние.

Это **не** живая передача: транспорт до CMAC проверен отдельно, а
flash-запись образа остаётся за G3/G4.

## Слот A целиком

[`slot_image.py`](slot_image.py) собирает и проверяет образ, который
пойдёт в слот A: stage-1 в `+0x00000..+0x1FFFF`, ОС в `+0x20000`, два
стёртых сектора счётчика в хвосте. Проверяются размер слота `0x2FE000`,
оба `Qq`-заголовка и CRC32, отсутствие наложения, граница счётчиков,
`SP`/`reset` ОС и чистота секторов счётчика:

```sh
python3 slot_image.py build --stage1 stage1-boot.fw --os os.fw -o slot-a.bin
python3 slot_image.py verify slot-a.bin
```

[`test_slot_image.py`](test_slot_image.py) дополнительно проверяет
round-trip `extract` и отказы: битый CRC, чужой magic, грязный счётчик,
обрезанный слот, слишком большой образ ОС, stage-1 больше 128 КиБ и
`reset` за пределами payload.

## RAM-rehearsal: ОС по BLE без записи flash (2026-12-03, live)

Самый безопасный «первый свет»: образ ОС линкуется в SRAM по
`0x20063800`, загружается туда через уже проверенный примитив
`0x0032`/subcmd 7 и запускается оттуда. **Ни один сектор QSPI, `Pp`,
счётчики и слоты A/B не адресуются.** При сбое векторная таблица ОС
делает `SYSRESETREQ`, при зависании срабатывает стоковый watchdog —
браслет возвращается в стоковую прошивку.

Окно — **14 КиБ `0x20063800..0x20067000`**. Живой дамп показал, что
`0x20060000..0x20063800` занят BLE/кучей (загрузка туда сбросила браслет
на `0x200635c8`), а по `0x2006708c` сток постоянно пишет флаг (чтение
возвращает `0x01` вместо образа). Поэтому прежние `0x20060000` и окно
`0x20070000` для живого прогона не годятся.

Цепочка:

1. [`upload_shell.S`](../2026-12-02-qspi-read/upload_shell.S) — новый
   гейт `M6B`/`W`, как у проверенного `bulk_shell`: диспетчер 2021
   отдаёт гейту только первый 9-байтовый кадр, поэтому запрос несёт
   максимум 9 байт. `M6B + offset u32 + pad(2)` ставит курсор в
   `0x20063800 + offset`, `W + 8 байт` пишет блок и сдвигает курсор.
   Разрешено только окно `0x20063800..0x20067000`; всё остальное уходит
   в настоящий гейт `0x132a4`.
2. 1759 блоков по 8 Б (образ 14 069 Б) идут обычными
   `0x0032`-сообщениями; переполнение нужно только для установки
   шелла. `M6B`/`W` не отвечают — проверка идёт обратным чтением.
3. [`ram_shell.S`](../2026-12-02-qspi-read/ram_shell.S) (`M6R`)
   читает окно обратно, хост сравнивает SHA-256.
4. [`ramboot.S`](ramboot.S) с `RAMBOOT_ADDR=0x20063800` выключает
   SysTick/MPU/IRQ, ставит `VTOR` и `MSP` из векторов образа и делает
   `bx` на reset. ОС собрана с `-DOS_RAM_BOOT -DOS_RAM_LINK` по
   [`os_skeleton_ram.ld`](os_skeleton_ram.ld); handoff вкомпилирован,
   `mark_healthy` и запись счётчиков отключены.

Проверки (`test_full_boot.py`, раздел 2d, 13 проверок загрузки + 4
проверки артефактов):

```
PASS: RAM-linked OS is at 0x20063800  [0x20063901]
PASS: RAM-linked OS image fits 14 KiB  [13797]
PASS: RAM-linked OS keeps the same stack top  [0x2007e000]
PASS: upload shell fits below the fake vtable  [312 bytes]
PASS: BLE block upload matches the RAM image  [13797/13797 bytes, first diff none]
PASS: RAM boot shell targets 0x20063800  [104 bytes]
PASS: uploaded OS used the compiled-in handoff  [0x48314253]
PASS: uploaded OS saw VTOR 0x20063800  [0x20063800]
PASS: uploaded OS cmac_boot returned 0  [0]
PASS: uploaded OS reports success  [0]
PASS: uploaded OS marker  [0x600dc0de]
```

`upload_shell` отдельно проверен в
[`test_shells.py`](../2026-12-02-qspi-read/test_shells.py) (разделы
8–10, 24 проверки): порядок блоков, курсор, границы окна, запрет записи
без arm, `M6S` и pass-through в настоящий гейт. `build.sh` собирает
артефакты и печатает план (`live_ramboot.py --stage plan`); полный
прогон — **895 PASS, 0 FAIL** без `payload.bin`.

Живой раннер — [`live_ramboot.py`](../2026-12-02-qspi-read/live_ramboot.py),
стадии `plan → install → upload → verify → boot` (плюс `restore`).

### Живой результат (2026-12-03)

Разрешение владельца на RAM-запись было получено; flash, `Pp`, счётчики и
слоты не адресовались. Несколько прогонов:

- upload 14 017/14 069 Б, 1753/1759 блоков; `M6R` readback совпал
  побайтно (SHA-256 `b42c2cc8…` у последней сборки), `ramboot` перевёл
  управление в ОС;
- маркеры в retired-странице `0x2007F000` подтвердили выполнение
  `os_main`, warm-детект (`CODE_BASE=0x35400`, `DATA_BASE=0x4B908`),
  привязку PDC entry 1 и `rc_cmac`;
- **перезапустить CMAC с хоста не удалось**: `BUSY_RESET`, снятие
  клока, `SYNCH_RESET` с поднятым PDC-входом и цикл `LDO_RADIO` не
  запускают стартовый код (сентинелы `0xDEADBEEF` в `.data/.bss`
  выживают, `DATA_BASE` остаётся `0x35400`). Только полный `SYSRESETREQ`
  переинициализирует контроллер;
- warm-attach (`OS_WARM_ATTACH`) обходит `cmac_boot()` и использует
  живой стоковый CMAC: команда `LE Set Event Mask` получает
  `04 10 01 00`, после чего контроллер замолкает в
  `WAIT_RANDOM_ADDR`. Advertising не включается; через ~27–39 с
  watchdog возвращает сток (`V1.0.6.20`).

Вывод: RAM-цепочка и warm-транспорт проверены живьём, но ОС пока не
вещает. Следующий шаг — **один** прогон со сборкой `--diag-cmi`: она
снимает read-only состояние драйвера CMI внутри CMAC и показывает,
забрал ли контроллер вторую команду (`rd` кольца) или забрал, но ответ
не дошёл. Запуски `boot`/`all` ограничены предохранителем (1 за 6 ч):
серия неудачных загрузок уводит браслет на экран обновления.
Подробности — [CMAC README §5.1–5.3](../2026-11-28-cmac/README.md) и
[RAM-rehearsal README §Предохранитель](../2026-12-02-qspi-read/README.md).


## Собранный образ

```
wrote .../zephyr.fw: 52752 bytes, payload 51728, crc32 0xD3730A5E
payload: 0xca10
stack:   0x20004220
entry:   0x00002a51
boot contract: PASS
```

sha256 `22691960bb79db87c16fc9ddd90ae270642fa60de392086b1198a05fe76e09a1`
(файл [`stage1-boot.fw`](stage1-boot.fw)).

`stage1_jump` — 60 байт Thumb, `stage1_boot_run` и проверки лежат в
flash; все функции QSPI-записи — в `.ramfunc`
(`0x20000200..0x20000ae0`), RAM-таблица векторов проверена.

## Чего это не доказывает

- Образ **не записан и не загружался**. Собственный QSPI write HAL
  проверен только моделью и Unicorn; живой DA1469x его ещё не видел.
- Нет настоящей ОС: скелет проверяет контракт, CMAC boot, BLE bring-up,
  включение advertising, GATT-сервер и mark-healthy, но не планировщик
  и драйверы. Сканирование и extended advertising есть как библиотеки с
  хостовыми тестами, но ОС их пока не использует; NimBLE не подключён.
- CMAC-регистры и CMI-рукопожатие на холодном пути в тесте
  смоделированы; H:4-события пира подготовлены тестом, M0+ не
  исполнялся. Живой warm-путь, наоборот, проверен на браслете: контроллер
  забирает команды и отдаёт вендорный статус, но заводской набор команд
  не совпадает с полным HCI (см. выше).
- Record-мап раздела 2 восстановлен из таблицы прошивки `0x217b94`
  (id/len/offset), реализован MIT-ридером и подтверждён живым дампом
  2026-12-03: запись `0x01` — MAC браслета, калибровки стёрты. Это
  означает, что на данном экземпляре сток и наша ОС используют
  `0x32`/дефолты; у другого экземпляра значения могут отличаться.
- `post_boot` восстанавливает публикацию очередей и флаг `0x11`.
  Подключён bring-up (`Reset → Read Local Version → Read BD_ADDR`) и
  legacy advertising с разбором LE Meta; NimBLE и GATT не подключены.
- `Pp.active` не коммитится. Это по-прежнему отдельный шаг после
  подтверждённой копии CMAC и здоровой загрузки ОС.
- RAM-rehearsal запускался на железе (2026-12-03): upload/readback и
  запуск ОС подтверждены, `Pp`/счётчики/слоты не тронуты. ОС пока не
  вещает: тёплый CMAC не перезапускается с хоста, а warm-attach
  останавливается на второй LE-команде. Именно поэтому образ не пишется
  во flash: цена ошибки — один сброс.

## Файлы

| Файл | Что это |
|---|---|
| [`stage1_boot_test.c`](stage1_boot_test.c) | хостовый тест контракта |
| [`test_stage1_jump.py`](test_stage1_jump.py) | Unicorn-тест трамплина |
| [`test_full_boot.py`](test_full_boot.py) | полный путь plan → CMAC → C-ОС → mark_healthy |
| [`plan_tool.c`](plan_tool.c) | хостовый план на 32-МиБ модели |
| [`os_skeleton.c`](os_skeleton.c) | C-ОС: handoff, CMAC, GATT-сервисы, BLE-цикл, mark_healthy |
| [`os_startup.S`](os_startup.S) / [`os_skeleton.ld`](os_skeleton.ld) | векторы, BSS, линковка в `0x16022400` |
| [`os_skeleton_ram.ld`](os_skeleton_ram.ld) | линковка ОС в SRAM `0x20063800` для BLE-rehearsal |
| [`ramboot.S`](ramboot.S) | `VTOR`/`MSP` → образ в SRAM (или XIP), без flash-записи |
| [`ble_hci.h`](ble_hci.h) / [`ble_hci.c`](ble_hci.c) | MIT-модуль bring-up: Reset → Read Local Version → Read BD_ADDR поверх CMI, ACL-маршрутизация и disconnect |
| [`ble_gatts.h`](ble_gatts.h) / [`ble_gatts.c`](ble_gatts.c) | MIT GATT-сервер: таблица атрибутов, ATT-запросы, CCCD, notify/indicate |
| [`ble_gatts_test.c`](ble_gatts_test.c) | 96 хостовых проверок сервера |
| [`ble_dfu.h`](ble_dfu.h) / [`ble_dfu.c`](ble_dfu.c) | MIT-сервис передачи образа `0xFEE0`: control/data/status, CRC-32, sink |
| [`ble_dfu_test.c`](ble_dfu_test.c) | 95 хостовых проверок передачи |
| [`slot_image.py`](slot_image.py) | сборка/проверка/извлечение образа слота A |
| [`test_slot_image.py`](test_slot_image.py) | негативные тесты раскладки слота |
| [`os_libc.c`](os_libc.c) | freestanding `memcpy`/`memset`/`memcmp`/`memmove` |
| [`os_stub.S`](os_stub.S) | синтетическая ОС для Unicorn |
| [`build.sh`](build.sh) | тесты + сборка образа, без железа |
| [`stage1-boot.fw`](stage1-boot.fw) | готовый `Qq`-образ (52 752 байта) |
| [`../../firmware/app/src/stage1_boot_glue.c`](../../firmware/app/src/stage1_boot_glue.c) | board glue |
| [`../../firmware/app/src/stage1_jump.S`](../../firmware/app/src/stage1_jump.S) | трамплин |
| [`../../experiments/2026-11-30-decompressor-overflow/qspi_stage1_boot.c`](../../experiments/2026-11-30-decompressor-overflow/qspi_stage1_boot.c) | чистая логика контракта |
