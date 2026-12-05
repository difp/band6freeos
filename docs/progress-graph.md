# Граф прогресса и гипотезы ускорения

Дата: 2026-12-05. База анализа: `band6freeos` @ `2b0ca81`
(13 коммитов, 299 tracked-файлов на этот момент). Дерево чистое.
Источники: `git log`, `STATUS.md`, `experiments/*/README.md`, отчёты G0–G2c,
`AUDIT.md`, `build.sh`, `tools/tests`, живые логи RAM-rehearsal.

> В репозитории одна git-ветка (`band6freeos`), 13 коммитов. Граф ниже —
> это **ветки исследовательской работы**, а не git-refs: они показывают,
> какие направления уже доказаны, какие остались офлайн и где стоят ворота.

## 1. Как читать статусы

| Цвет | Статус | Значение |
|---|---|---|
| 🟩 зелёный | done | доказано и зафиксировано тестом/отчётом |
| 🟦 синий | live | проверено на браслете |
| 🟨 жёлтый | offline | работает в модели/Unicorn/хосте, на железе не проверено |
| 🟥 красный | blocked | закрыто воротами, неизвестностью или отсутствием железа |
| ⬜ серый | external | требует покупки/вскрытия/действия владельца |

## 2. Граф веток прогресса

```mermaid
flowchart TD
    classDef done fill:#c8e6c9,stroke:#2e7d32,color:#1b5e20
    classDef live fill:#bbdefb,stroke:#1565c0,color:#0d47a1
    classDef off fill:#fff3c4,stroke:#f9a825,color:#5f4b00
    classDef block fill:#ffcdd2,stroke:#c62828,color:#7f0000
    classDef ext fill:#e0e0e0,stroke:#616161,color:#212121
    classDef trunk fill:#d1c4e9,stroke:#4527a0,color:#311b92

    T["MIT-прошивка на браслете<br/>без вскрытия и без потери стока"]:::trunk

    subgraph A["A · Стоковый DFU и подпись"]
        A1["Образ 1.0.6.20 разобран<br/>ECDSA secp256k1"]:::done
        A2["D5 проверяет HMFWSIGN<br/>свой образ отвергнут 0x43"]:::done
        A3["0x82 decompressor overflow<br/>найден офлайн"]:::off
        A4["PIVOT: 0x0011 закрыт P0_25<br/>цель 0x0016/0x0017"]:::block
    end

    subgraph B["B · BLE-эксплойт и RAM"]
        B1["Гейт 0x0032 открыт auth<br/>токен=0, живьём"]:::live
        B2["2021 code-exec<br/>vtable hijack, живьём"]:::live
        B3["RAM shells: upload/readback/boot<br/>живьём, flash не тронут"]:::live
        B4["H:4 mailbox<br/>офлайн до ADVERTISING"]:::off
        B5["Warm-attach CMAC<br/>одна команда, потом молчит"]:::block
    end

    subgraph C["C · QSPI и слоты"]
        C1["Read-only dump: Pp, слоты, QSPIC<br/>живьём"]:::live
        C2["MIT QSPI HAL + модель<br/>107 проверок"]:::off
        C3["G0/G1/G2/G2b/G2c<br/>неактивный A пишется живьём"]:::live
        C4["G3: Pp.update=A<br/>закрыто"]:::block
        C5["G4: Pp.active=A<br/>закрыто"]:::block
    end

    subgraph D["D · Stage-1"]
        D1["Контракт, fail-safe, модель<br/>офлайн"]:::done
        D2["stage1-boot.fw 52 752 Б<br/>собран"]:::done
        D3["Stage-1 в A+0<br/>живьём, не запускался"]:::live
        D4["OS Qq в A+0x20000<br/>19 493 Б, не записан"]:::block
    end

    subgraph E["E · MIT OS и BLE"]
        E1["CMAC loader + CMI driver<br/>офлайн"]:::off
        E2["HCI/ATT/GATT/DFU<br/>304/70/96/95 PASS"]:::off
        E3["OS skeleton + GATT loop<br/>RAM-rehearsal живьём"]:::live
        E4["Собственный advertising<br/>живьём не подтверждён"]:::block
        E5["Pairing/encryption<br/>не начато"]:::block
    end

    subgraph F["F · Установка и откат"]
        F1["End-to-end OTA офлайн<br/>не собран"]:::block
        F2["G3-триал<br/>закрыт"]:::block
        F3["Persistent install<br/>закрыт"]:::block
    end

    subgraph G["G · Железо и восстановление"]
        G1["Донорский браслет / dev kit<br/>нет"]:::ext
        G2["Вскрытие, SWD, OTP<br/>не начато"]:::ext
        G3["DTS/pinctrl<br/>пусто"]:::ext
    end

    T --> A1 --> A2 --> A3 --> B2
    A2 --> A4
    B1 --> B2 --> B3
    B3 --> E3
    A3 --> C2
    C1 --> C2 --> C3 --> D3
    D1 --> D2 --> D3 --> D4
    D4 --> C4
    C2 --> C4
    C4 --> F2 --> F3
    B3 --> E1 --> E2 --> E3
    B4 --> E4
    E3 --> E4
    E2 --> F1
    C2 --> F1
    E4 --> F1
    F1 --> F3
    G1 --> F2
    G2 --> G1
```

### 2.1 Буквальная git-история (линейная)

```mermaid
gitGraph
    commit id: "91c928f"
    commit id: "132b988"
    commit id: "6823520"
    commit id: "4afb1e9"
    commit id: "2b87bbc"
    commit id: "d05e21e"
    commit id: "323d5c8"
    commit id: "5ee95ef"
    commit id: "b9c0d14"
    commit id: "98bcab6"
    commit id: "6827ce2"
    commit id: "5154ae8"
    commit id: "2b0ca81"
```

### 2.2 Хронология

| Дата | Событие | Статус |
|---|---|---|
| 2026-11-28 | официальный образ, подпись ECDSA, auth, DFU-клиент | done |
| 2026-11-29 | `HMFWSIGN` подтверждён на браслете, offline-эмуляция | done |
| 2026-11-30 | `0x82` overflow, RAM-shellcode, полный offline-путь | offline |
| 2026-12-01 | живые D5/D6, resource v59, отказ от штатного DFU | done |
| 2026-12-02 | code-exec, QSPI read, G0/G1/G2 | live |
| 2026-12-03 | G0b/G2c, RAM-rehearsal, H:4, GATT-сервер | live/offline |
| 2026-12-04 | BLE-сервис передачи образа `0xFEE0` | offline |
| 2026-12-05 | этот граф и анализ | — |

## 3. Два критических пути (главный вывод анализа)

### 3.1 Путь №1 — первый persistent install

```mermaid
flowchart LR
    classDef live fill:#bbdefb,stroke:#1565c0,color:#0d47a1
    classDef off fill:#fff3c4,stroke:#f9a825,color:#5f4b00
    classDef block fill:#ffcdd2,stroke:#c62828,color:#7f0000
    P0["Stage-1 в A+0<br/>52 752 Б · живьём"]:::live
    P1["OS Qq в A+0x20000<br/>19 493 Б · G2d"]:::block
    P2["Retained breadcrumbs<br/>stage-1 + OS"]:::off
    P3["G3: Pp.update=A<br/>один reset"]:::block
    P4["Холодная загрузка<br/>stage-1 → OS → CMAC"]:::off
    P5["Первый persistent install"]:::block
    P0 --> P1 --> P2 --> P3 --> P4 --> P5
```

Этот путь **не требует**, чтобы собственный OS advertising заработал:
первый образ приходит по BLE через стоковое приложение и `0x82`-эксплойт
(этим уже записан stage-1 в G2c). Требуются только:

1. записать OS Qq в неактивный слот A (G2d, обратимо);
2. доказать MIT QSPI HAL на scratch-секторе (иначе stage-1 не сможет
   безопасно вести счётчик/`Pp`);
3. получить «да» на G3 и один reset;
4. иметь breadcrumbs, чтобы неудачный холодный старт был диагностируем,
   а не «чёрным ящиком».

### 3.2 Путь №2 — собственная OTA после установки

```mermaid
flowchart LR
    classDef live fill:#bbdefb,stroke:#1565c0,color:#0d47a1
    classDef off fill:#fff3c4,stroke:#f9a825,color:#5f4b00
    classDef block fill:#ffcdd2,stroke:#c62828,color:#7f0000
    Q0["Cold-boot CMAC<br/>+ advertising"]:::block
    Q1["GATT DFU 0xFEE0<br/>95 PASS"]:::off
    Q2["MIT QSPI HAL<br/>scratch proof"]:::off
    Q3["Запись неактивного слота"]:::block
    Q4["Stage-1 commit / rollback"]:::block
    Q0 --> Q1 --> Q2 --> Q3 --> Q4
```

Этот путь включает warm-attach CMAC, собственный advertising, DFU-сервис,
QSPI HAL и commit. Он важен для продукта, но **не блокирует путь №1**.
Поэтому дальнейшие живые прогоны warm-attach не должны стоять на
критическом пути первого install.

## 4. Анализ проделанной работы

### 4.1 Метрики

| Метрика | Значение | Источник |
|---|---|---|
| git-коммитов | 13 (на `2b0ca81`) | `git rev-list --count 2b0ca81` |
| tracked-файлов | 299 (плюс этот документ) | `git ls-tree -r --name-only 2b0ca81 \| wc -l` |
| экспериментов | 16 | `experiments/*/` |
| ADR | 6 | `docs/decisions/` |
| документация | 31 808 слов (на `2b0ca81`) | `docs/**/*.md` |
| C/H в stage-1/OS/BLE | 7 858 строк | `wc -l` |
| AUDIT | 2 504 строки | `AUDIT.md` |
| STATUS | 97 done, 14 open (96 на `2b0ca81`) | `STATUS.md` |
| tools unit tests | 190 OK | `unittest discover` |
| build checks | 895 PASS (911 с payload) | `build.sh` |
| тестовых файлов | 25 | `*test*` |

### 4.2 Что доказано живьём, а что только офлайн

| Область | Живьём | Офлайн | Вывод |
|---|---|---|---|
| BLE auth/exploit | `0x0032` token, 2021 code-exec, RAM shells | модели 2021-парсера, vtable | канал управления есть |
| QSPI read | G0b, `Pp`, слоты, QSPIC context | парсеры, `g0_offline_test` | чтение доказано |
| QSPI write | G1/G2/G2b/G2c через **стоковые** `0xd1a22/0xd19f0` | MIT HAL, модель 107 PASS | запись есть, MIT HAL — нет |
| Stage-1 | записан в A+0, **не запускался** | контракт, модель, Unicorn | образ готов, boot не проверен |
| CMAC | warm-attach: одна команда, затем молчание | cold boot + H:4 → ADVERTISING | cold path не проверен |
| OS | RAM-rehearsal: upload/readback/boot | GATT/DFU 96+95 PASS | OS работает, но не вещает |
| OTA | нет | компоненты по отдельности | сквозного пути нет |
| Rollback | нет | модель, 5 сценариев | логика есть, железо — нет |
| Восстановление | нет | — | нет donor/SWD |

### 4.3 Где на самом деле узкое место

| Узел | Почему это узко | Что разблокирует |
|---|---|---|
| OS Qq не записан в A+0x20000 | G3 бессмысленен: booter загрузит неполный слот | G2d (5 секторов, обратимо) |
| G3 закрыт | нет холодного старта → нет проверки stage-1/OS/CMAC | G2d + breadcrumbs + HAL proof + «да» |
| MIT QSPI HAL не проверен на железе | stage-1 пишет счётчик/`Pp` этим HAL; ошибка = потеря rollback | scratch-сектор в неактивном A |
| Warm-attach CMAC | блокирует только RAM-rehearsal и путь №2 | диагностический прогон, не срочно для №1 |
| Ключ приложения устарел | блокирует live BLE-тесты и DFU | новый ключ/перепривязка + keyring |
| Нет recovery | любая ошибка G3 необратима → риск-аппетит падает | donor/dev kit/SWD |

### 4.4 Что ускоряло и что тормозило

**Ускоряло:**

- дизассемблирование CMAC и модели (`cmi_model.py`, `qspi_hal` модель,
  `stage1_model.py`) — каждый живой прогон стал проверкой гипотезы, а не
  поиском вслепую;
- RAM-shells и retained-страница: живые прогоны без flash-записи;
- обратимая запись в неактивный слот: G1/G2/G2b/G2c дали реальные данные
  без изменения `Pp`;
- модульные контракты (`sink`, `HAL`, `Cmi`, `GATT`) — тесты не требуют
  железа и быстро локализуют регрессии;
- дисциплина отчётов: у каждого живого шага есть sha256, read-back и G0.

**Тормозило:**

- тупик штатного DFU: подпись `HMFWSIGN` не обходится, пришлось уходить в
  `0x82`-overflow (правильный pivot, но потерянное время);
- хрупкость auth: перепривязка Zepp Life меняет адрес и ключ, live-тесты
  падают на `0x25`;
- серия warm-attach прогонов: CMAC обслуживает одну команду, каждый прогон
  ограничен предохранителем 1/6 ч;
- дрейф документации: README/STATUS отставали от тестов (736 vs 895) —
  исправлено 2026-12-04;
- 14-КиБ окно RAM: h4-сборка 13 339 Б, свободно 997 Б; следующая фича
  упрётся в размер.

### 4.5 Риски

| Риск | P | I | Смягчение | Гипотеза |
|---|---|---|---|---|
| G3 «окирпичивает» браслет | средняя | высокий | breadcrumbs, rollback-модель, recovery | H2, H9 |
| MIT HAL портит счётчик/`Pp` | средняя | высокий | scratch-proof до G3 | H4 |
| Stage-1 падает до rollback | средняя | высокий | fail-safe, breadcrumbs, наблюдаемый G3 | H2 |
| Warm-attach тупик | высокая | средний | не ставить на путь №1 | H1, H5 |
| Ключ/auth | высокая | низкий | keyring + preflight | H6 |
| 14-КиБ окно | средняя | средний | `-Oz`, `OS_MIN`, второй hole | H7 |
| Нет pairing/encryption в OS | средняя | средний | отдельный этап после install | — |
| Один браслет | высокая | высокий | donor/dev kit | H9 |

## 5. Гипотезы ускорения

### 5.1 Приоритеты

| ID | Гипотеза | Ускоряет | Эффект | Труд | Риск | Приоритет |
|---|---|---|---|---|---|---|
| H1 | Записать полный слот A (stage-1 + OS) сейчас | путь №1 | G3 становится осмысленным | 1 день + live | низкий | **P0** |
| H2 | Retained breadcrumbs в stage-1 и XIP OS | путь №1 | G3 становится диагностируемым | 1 день | низкий | **P0** |
| H3 | End-to-end offline OTA harness | оба | ловит стыки до железа | 2–3 дня | нет | **P0** |
| H4 | MIT QSPI HAL proof на scratch-секторе | путь №1 | снимает главный риск G3 | 1–2 дня + live | низкий | **P1** |
| H5 | Диагностическое дерево warm-attach CMAC | путь №2 | прекращает слепые прогоны | 1 live-прогон | низкий | **P1** |
| H6 | Keyring + preflight для auth | live BLE | возвращает DFU/тесты | часы + телефон | низкий | **P1** |
| H7 | Запас по размеру RAM-образа | rehearsal | +2 КиБ headroom | 1 день | низкий | **P2** |
| H8 | `gate.py`: проверяемые предусловия G3/G4 | процесс | меньше ручного риска | 1 день | низкий | **P2** |
| H9 | Donor band / dev kit / SWD | всё | превращает G3 в обратимый | деньги/время | нет | **P2** |

### 5.2 Карточки P0

#### H1. Записать полный слот A (G2d)

**Гипотеза.** Если записать OS Qq в `A+0x20000` тем же стоковым
updater-ом, что и G2c, то первый install перестаёт зависеть от
warm-attach CMAC и собственного advertising.

**Почему это дешево.** G2c уже записал 13/13 секторов в неактивный A
через `0xd1a22/0xd19f0`, `Pp` не тронут. OS `.fw` — 19 493 Б, это ещё
5 секторов. Слот A неактивен, `Pp` указывает на B; запись обратима.
`slot_image.py` уже проверяет раскладку (26 PASS).

**Эксперимент.**

1. Добавить `IMG_START`/`--base` в `bulk_shell.S` и `slot_write.py`
   (сейчас окно жёстко `0x2000`).
2. Собрать `os_skeleton.fw` (19 493 Б).
3. Бэкап окна `0x22000..0x27000`.
4. Записать 5 секторов, read-back, сверить sha256.
5. G0 read-only: `Pp`/slot B не изменились.

**Критерий успеха.** Read-back побайтно равен `.fw`; `Pp` всё ещё
`active = update = 0x400000`, CRC16 `0xE9AD`; `slot_image.py verify` PASS;
ребута нет.

**Цена/риск.** 1 день + одна live-сессия; риск низкий (неактивный слот,
обратимо). Нужно отдельное «да» владельца на live-запись.

#### H2. Retained breadcrumbs для холодного пути

**Гипотеза.** Если stage-1 и XIP-OS будут писать коды фаз в
`0x2007F000` (retained 4 КиБ, переживает reset), то неудачный G3 даст
точку отказа, а не «чёрный ящик».

**Почему это нужно.** Сейчас `BREADCRUMB` включён только под
`OS_RAM_BOOT`; в XIP-сборке он no-op, у stage-1 разметки нет вовсе.
Retained-страница уже проверена в RAM-rehearsal: маркеры пережили reset.

**Коды (пример).**

```text
stage-1: 0x51 вход, 0x52 Pp прочитан, 0x53 слот проверен, 0x54 jump
OS:      0x60 старт, 0x61 CMAC boot, 0x62 HCI, 0x63 advertising, 0x64 healthy
```

**Эксперимент.** Добавить `STAGE1_MARK()` и включить `BREADCRUMB` для
XIP; в Unicorn-тесте форсировать отказ на каждой фазе и проверить код.
Живой сценарий: после G3, если OS не вещает, прочитать страницу тем же
`0x0032`-read-shell без перезагрузки.

**Критерий успеха.** Для каждого форсированного отказа — ровно один
ожидаемый код; в успешном прогоне — последовательность до `0x64`.

**Цена/риск.** 1 день; риск низкий, flash не пишется.

#### H3. End-to-end offline OTA harness

**Гипотеза.** Если собрать один тест «фейковый central → ATT/GATT →
`ble_dfu` → QSPI-модель → образ слота A → stage-1 → холодная загрузка
ОС», то интерфейсные ошибки всплывут до G3.

**Почему это нужно.** Компоненты зелёные по отдельности (HCI 304, ATT 70,
GATT 96, DFU 95, QSPI-модель 107, full boot 119), но ни один тест не
пересекает все границы. Именно там обычно и ломается.

**Эксперимент.** `test_ota_e2e.py`: central подключается, MTU 185,
discover `0xFEE0`, `BEGIN` на 100 КиБ, чанки по 181 Б, `END`; sink пишет
в модель QSPI по адресу `A+0x20000`; затем `slot_image.verify`,
`stage1_model` и холодный boot в Unicorn; проверить `mark_healthy`.

**Критерий успеха.** Одна команда, 0 FAIL, полный путь; повтор с битым
CRC и с обрывом на середине даёт ожидаемые ошибки.

**Цена/риск.** 2–3 дня; риск нулевой (офлайн).

### 5.3 Карточки P1

#### H4. MIT QSPI HAL proof на scratch-секторе

**Гипотеза.** Если прогнать именно `qspi_hal.c` (erase/program/read-status)
на свободном секторе неактивного A, то G3 перестаёт зависеть от
непроверенного HAL.

**Почему.** G2c писал **стоковыми** `0xd1a22/0xd19f0`; MIT HAL имеет 107
модельных проверок, Unicorn-replay и тайминг-бюджет, но железа не видел.
Именно этот HAL stage-1 использует для счётчика и `Pp`.

**Эксперимент.** Scratch-сектор в A (вне образа и вне
`0x2FE000/0x2FF000`), бэкап, erase → program паттерна → read-back →
повторный erase → read-back `FF`; G0 после. Один live-сеанс.

**Критерий.** Побайтное совпадение, второй erase чист, `Pp`/slot B
нетронуты, G0 PASS.

**Цена/риск.** 1–2 дня + live; риск низкий (неактивный слот, обратимо).
Нужно «да» владельца.

#### H5. Диагностическое дерево warm-attach CMAC

**Гипотеза.** Один прогон `--diag-h4` с чтением retained-маркеров
локализует остановку в одном из трёх мест: кольцо не забрано, забрано без
ответа, ответ потерян.

**Дерево.**

| Наблюдение | Вывод | Правка |
|---|---|---|
| `rd` не сдвинулся | парсер/kick не сработал | первый кадр ровно `01 03 0c 00`, проверить PDC |
| `rd` сдвинулся, события нет | ответный путь/IRQ не взведён | S2C `rd/wr`, ack `CMAC2SYS`, PDC |
| состояние `WAIT_RANDOM_ADDR` | команда принята, ответа нет | таймаут/повтор kick, порядок команд |

**Критерий.** Получен один из трёх кодов; следующий шаг — не «ещё один
слепой прогон», а конкретная правка.

**Цена/риск.** Один live-прогон (fuse 1/6 ч), RAM-only.

#### H6. Keyring и preflight для auth

**Гипотеза.** Устаревший ключ — процессная проблема: если хранить ключи
по bonded-адресу и preflight отказывается работать со stale-ключом, live
BLE-тесты перестанут падать на `0x25`.

**Почему.** Браслет перепривязался как `C1:0A:48:EE:DA:AB`, старый
`authkey.txt` исторический; успешная auth Zepp Life пишет `token=0`,
который живёт до reboot.

**Эксперимент.** `--key-file`/keyring по адресу; preflight сравнивает
адрес/ключ и требует свежий; пользователь один раз перепривязывает и
отдаёт ключ.

**Критерий.** `dfu preflight` → `auth: yes`; `--stage rehearse` проходит.

**Цена/риск.** Часы + действие телефона; риск низкий.

### 5.4 Коротко P2

- **H7. Запас RAM.** h4-сборка 13 339 Б при окне 14 336 Б (997 Б).
  `-Oz` + выключение `OS_DIAG_*` в live-сборке; если мало — искать второй
  проверенный hole read-only. Критерий: ≥2 КиБ свободно.
- **H8. `gate.py`.** Исполняемые предусловия G3/G4 (HAL proof, slot
  verify, CMAC copy, recovery). Критерий: G3 нельзя запустить, пока
  проверки не PASS.
- **H9. Recovery.** Donor XMSH15HM или DA14695 dev kit + SWD/UART.
  Критерий: учебное восстановление на доноре. Это единственное, что
  превращает G3/G4 из «односторонних» в обратимые.

## 6. Рекомендуемый порядок

1. **Сейчас, офлайн, без разрешений:** H2 (breadcrumbs) + H3 (E2E OTA).
   Они не трогают браслет и сразу дают доказательства для G3.
2. **Одна live-сессия (нужно «да»):** H1 (G2d, 5 секторов) + H4
   (scratch-proof HAL) + G0. Это один заход, а не три.
3. **Если H1/H4 зелёные:** H2 уже даёт диагностику; запросить G3 (один
   reset) с планом отката.
4. **Параллельно:** H6 (ключ) для live BLE; H5 — только если путь №2
   (собственная OTA) становится приоритетом.
5. **Бюджет:** H9 (donor/dev kit) — как только появится возможность;
   H7/H8 — гигиена.

## 7. Проверка (команды и ожидаемые результаты)

```sh
cd miband6-open
git log --oneline -5 2b0ca81             # HEAD анализа -> 2b0ca81
git rev-list --count 2b0ca81             # 13
git ls-tree -r --name-only 2b0ca81 | wc -l   # 299
grep -c '^- \[x\]' STATUS.md             # 97 (96 на 2b0ca81)
grep -c '^- \[ \]' STATUS.md             # 14
cd tools && PYTHONPATH=src python3 -m unittest discover -s tests
                                         # Ran 190 tests ... OK
cd ../experiments/2026-12-02-stage1-chainload && ./build.sh
                                         # 895 содержательных PASS, 0 FAIL
mkdir -p /tmp/opencode/stage1-full-boot
python3 -c "import test_full_boot as t; print(t.build_os().stat().st_size)"
                                         # 19493
```

> Почему `grep -c PASS` в логе даёт 818, а не 895: часть suite'ов
> печатает только финальный `PASS: 0 failure(s)` (он считается один раз),
> а `895` — сумма содержательных проверок по suite'ам:
> 64 + 304 + 70 + 96 + 95 + 84 + 12 + 16 + 119 + 9 + 26.

Живые факты, на которые опирается граф:

- G2c: 13/13 секторов, read-back sha256
  `22691960…e09a1`, `Pp` `active = update = 0x400000`, CRC16 `0xE9AD`,
  `experiments/2026-12-02-qspi-read/G2C-REPORT.md`.
- Warm-attach: одна команда, затем `WAIT_RANDOM_ADDR`, advertising нет,
  watchdog возвращает сток через ~27–39 с,
  `experiments/2026-12-02-stage1-chainload/README.md` §Живой результат.
- H:4 офлайн доходит до `ADVERTISING`, `test_h4_tx.py`; живой прогон ещё
  не подтвердил.
- RAM-образ h4: 13 339 Б, окно 14 336 Б, `os_skeleton_ram.ld`.
- OS `.fw` для слота A: 19 493 Б, payload 18 469 Б (сборка 2026-12-05).

## 8. Что это меняет в плане

- Приоритет смещается с «заставить warm-attach CMAC вещать» на
  «дописать OS в неактивный слот и подготовить диагностируемый G3».
- Собственная BLE-OTA (`0xFEE0`, H:4, GATT) остаётся важной, но это
  путь №2; его не нужно смешивать с первым install.
- Появляется измеримый Definition of Done для ближайшего этапа:
  полный слот A записан и проверен, breadcrumbs работают, HAL доказан на
  scratch, G3 имеет план отката и читаемую точку отказа.
