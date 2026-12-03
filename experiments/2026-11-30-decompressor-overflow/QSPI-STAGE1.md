# Stage-1 QSPI boot manager

Обновлено: 2026-12-02. Это C-реализация логики, которую проверяет
[`stage1_model.py`](stage1_model.py). Железо здесь не трогается: чтение,
стирание и запись QSPI приходят через `struct stage1_ops`, поэтому драйвер
тестируется на хосте, а плата-специфичная обвязка пишется отдельно.

Живой дамп 2026-12-02 (read-only, через `../2026-12-02-qspi-read/`)
уточнил раскладку этого браслета:

```
Pp.active = Pp.update = 0x400000      -> активен и является стоком слот B
Pp.burstcmda = 0xA82000EB             (не 0xA8A500EB из профиля утилиты!)
Pp.burstcmdb = 0x00000066
config       = 31 02 07, длина 3
слот A (0x2000) содержит .res staging-поток, не загрузочный Qq
CRC32 слота B == CRC32 официального PANGU_L_1.0.6.20.fw (0x60a76f66)
```

Поэтому **на этом браслете stock = 0x400000, custom = 0x2000**, а не
наоборот. Компиляционные `STAGE1_STOCK_BASE`/`STAGE1_CUSTOM_BASE` —
только тестовые значения; живой загрузчик обязан вызвать
`stage1_resolve_slots()` (или `stage1_init_ex()` с активным слотом в
качестве stock).

Файлы:

* [`qspi_stage1.h`](qspi_stage1.h) — API и инварианты;
* [`qspi_stage1.c`](qspi_stage1.c) — реализация;
* [`qspi_stage1_boot.h`](qspi_stage1_boot.h) /
  [`qspi_stage1_boot.c`](qspi_stage1_boot.c) — контракт chainload:
  проверка `Qq`-образа ОС, поиск/копия CMAC, handoff;
* [`qspi_stage1_test.c`](qspi_stage1_test.c) — 78 хостовых проверок;
* [`../../experiments/2026-12-02-stage1-chainload/`](../2026-12-02-stage1-chainload/README.md)
  — 50 хостовых проверок контракта, Unicorn-тест трамплина и собранный
  загрузочный образ.

## Зачем это нужно

ROM DA1469x грузит `Pp.update`, если он отличается от `Pp.active`, и не
считает попытки. Если кастомный образ падает до инициализации, браслет
уходит в bootloop, а автоматического отката при выключенном Secure Boot
нет. Stage-1 загрузчик закрывает это: он живёт в стоковом слоте,
считает попытки в хвосте кастомного слота и после N неудач возвращает
`Pp.update = Pp.active`.

## API

| Функция | Назначение |
|---|---|
| `stage1_init` / `stage1_init_ex` | привязывает HAL и адреса слотов |
| `stage1_pp_read` / `stage1_pp_write` | две копии `Pp` с CRC-16, backup-first; сохраняет burst/config |
| `stage1_resolve_slots` | `stock = active`, `custom = другой слот` (на живом: B/A) |
| `stage1_cmac_source_check` | проверяет, что factory-CMAC на месте в стоковом слоте (`stock + 0x400 + 0x15260c`); блоб не копируется |
| `stage1_counter_load` / `stage1_counter_bump` / `stage1_counter_reset` | A/B счётчик попыток |
| `stage1_install` | `active = stock`, `update = custom`; отказывается, если `active` уже кастомный |
| `stage1_boot_decide` | решение на текущую загрузку: stock / custom / rollback |
| `stage1_mark_healthy` | обнуляет счётчик после успешного старта ОС |
| `stage1_commit_custom` | `active = custom`; только после подтверждённой копии CMAC и здоровой загрузки |

`stage1_boot_decide` возвращает одно из:

* `STAGE1_BOOT_STOCK` — `update == active`, ROM грузит активный слот;
* `STAGE1_BOOT_CUSTOM` — попытка посчитана, можно прыгать в кастомный слот;
* `STAGE1_ROLLBACK` — `update` приравнен к `active`, нужен сброс;
* `STAGE1_ROLLBACK_RETRY` — запись `Pp` не удалась, повторить на следующем старте.

## Инварианты безопасности

1. **Стоковый слот не трогается.** Любой `erase`/`program`, пересекающий
   `[stock_base, stock_base + slot_size)`, отклоняется, а
   `rejected_stock_writes` увеличивается. Сток — это **активный** слот
   (`Pp.active`), на живом браслете `0x400000`; в нём лежит заводской
   образ CMAC. `stage1_resolve_slots()` выставляет границы из `Pp`.
2. **`Pp` пишется backup-first и не теряет burst/config.** Сначала сектор
   `0x1000`, затем `0x0`; пишется весь сектор, а `active`/`update`
   меняются в прочитанном заголовке. Если обе копии невалидны,
   `stage1_pp_write` отказывается создавать заголовок с нуля: иначе
   потерялись бы `burstcmda=0xA82000EB`, `burstcmdb` и `31 02 07`, и ROM
   мог бы не поднять QSPI.
3. **Коммит `active = custom` запрещён без копии CMAC.** Пока
   `cmac_blob_saved()` не вернул 1, `stage1_commit_custom` возвращает
   `STAGE1_ERR_NO_BACKUP`. Это не даёт затереть единственный источник
   заводского блоба.
4. **Коммит запрещён при ненулевом счётчике.** Если кастомный образ ещё
   не доказал, что стартует, `stage1_commit_custom` возвращает
   `STAGE1_ERR_UNHEALTHY`.
5. **Повторная установка поверх коммита запрещена.** `stage1_install`
   отказывается, если `Pp.active != stock`.
6. **Torn write счётчика не теряет старую запись.** Каждая запись — два
   сектора с `seq`/`count`/CRC; при обрыве валидной остаётся предыдущая,
   а новая последовательность берётся как `max(seq) + 1`.
7. **Factory-CMAC остаётся в стоковом слоте.** MIT-образ читает его
   оттуда при каждом старте и не включает в себя. `stage1_cmac_source_check`
   проверяет только векторную таблицу Cortex-M0+ (SP в SRAM, Thumb-reset),
   чтобы отличить живой блоб от `FF`.
8. **Нет подтверждённой попытки — нет прыжка в custom.** Если
   `stage1_counter_bump()` не смог записать запись и прочитать её обратно,
   `stage1_boot_decide()` не возвращает `BOOT_CUSTOM`: он пытается
   откатить `Pp.update = Pp.active`. Иначе падающий образ зациклился бы
   навсегда, потому что счётчик никогда не дошёл бы до лимита.

## Проверки

`qspi_stage1_test.c` гоняет 12 сценариев (78 проверок):

1. здоровый кастомный образ: попытка считается, `active` остаётся стоком;
2. вечное падение: N попыток, затем rollback и загрузка стока;
3. обрыв питания при записи счётчика: счётчик не растёт, stage-1
   откатывается на сток, а не прыгает в custom;
3b. отказ и счётчика, и rollback-записи `Pp`: `ROLLBACK_RETRY`, в custom
   не прыгаем;
4. обрыв питания при rollback-записи `Pp`: backup спасает, откат проходит;
5. повторная установка после отката;
6. запреты коммита: нет копии CMAC, ненулевой счётчик, коммит и повторная
   установка поверх коммита;
7. валидация слотов и fallback на backup при битом CRC;
8. защита стокового слота: запись в пересекающийся слот отклоняется;
9. отсутствующий `Pp`: решение `BOOT_STOCK` и код `ERR_INVALID_PP`;
10. разрешение слотов по `Pp`: при `active = B` stock становится B, а
    custom — A.

Сборка и запуск:

```sh
cc -std=c99 -Wall -Wextra -Werror -O2 \
    qspi_stage1.c qspi_stage1_test.c -o /tmp/stage1_test
/tmp/stage1_test
# all 78 stage-1 checks passed
```

## Read-only диагностический образ (2026-12-02)

Stage-1 уже собран в настоящий `Qq`-образ с HAL, который умеет только
читать (alias `0x36000000`) и **отказывает** в `program`/`erase`. Образ
печатает `stock`/`custom`, `Pp.active`/`Pp.update` и выбранное действие,
но не может изменить ни байта; `commit` невозможен, потому что callback
копии CMAC возвращает 0.

```sh
MODE=stage1 WRAP=1 ./scripts/build-firmware.sh
# current source (fail-safe): 49 552 bytes, payload CRC32 0xC7ABED2A,
# base-0, entry 0x26ad, boot contract PASS
```

Новая сборка сохранена как
[`stage1-readonly-failsafe.fw`](../2026-12-02-stage1-image/stage1-readonly-failsafe.fw)
(sha256 `d54617a4…`) и в G2b записана в слот A: 13 секторов, полный
read-back совпал, контрольный G0 — 17/17 PASS
([`G2B-REPORT.md`](../2026-12-02-qspi-read/G2B-REPORT.md)). Более старый
49 520-байтовый `stage1-readonly.fw` остаётся только историческим
артефактом G2; на браслете его больше нет.

Хостовый тест того же glue: 6 сценариев / 21 проверка, каждый сравнивает
весь RAM-образ до/после (`experiments/2026-12-02-stage1-image/`).
Подробности:
[`../2026-12-02-stage1-image/README.md`](../2026-12-02-stage1-image/README.md).

Секторные буферы в `qspi_stage1.c` вынесены в общий статический scratch:
пять функций держали по 4 КБ на стеке, а главный стек Zephyr — 2 КБ.
Boot manager однопоточный, поэтому общий буфер безопасен; все 78 проверок
проходят.

## Что осталось

* **Плата-специфичный QSPI write HAL**: переносимый драйвер уже написан и
  проверен на модели QSPIC+NOR (45 проверок, включая полный
  `install → rollback`), board glue компилируется под Cortex-M33 и кладёт
  все функции в `.ramfunc`. Драйвер встроен в диагностический образ за
  `STAGE1_WRITE=1` и закрыт runtime-замком `stage1_diag_arm()`, который
  `main()` не снимает. Окно manual mode дополнительно закрыто RAM-таблицей
  векторов и заглушкой для NMI/HardFault (`qspi_critical.c`, аудит —
  [`IRQ-AUDIT.md`](../2026-12-02-qspi-write/IRQ-AUDIT.md)). Осталась
  проверка на живом DA1469x/dev kit: тайминги, вход в исключение и
  точная часть флеша.
  См. [`../2026-12-02-qspi-write/`](../2026-12-02-qspi-write/README.md).
* **Прыжок в кастомный образ**: контракт реализован оффлайн —
  [`qspi_stage1_boot.c`](qspi_stage1_boot.c) проверяет `Qq`-образ ОС по
  `custom+0x20000`, находит и копирует factory-CMAC, а трамплин
  [`stage1_jump.S`](../../firmware/app/src/stage1_jump.S) выставляет
  `VTOR`/`MSP` и передаёт handoff. Хостовый тест — 64 проверки,
  Unicorn — 16; образ `2026-12-02-stage1-chainload/stage1-boot.fw` прошёл
  `check-boot`. Остались реальная ОС и живая проверка драйвера.
* **Живой прогон** на DA14695 dev kit или втором браслете. На единственном
  браслете запись `Pp` не выполняется без явного разрешения владельца.
