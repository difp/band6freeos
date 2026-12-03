# Read-only dump: раздел `ble_platform` (4 КБ)

Дата: 2026-12-03. **ВЫПОЛНЕНО** с разрешения владельца.

Результат: `ble_platform-2026-12-03.bin`, 4096 байт, sha256
`0046234472bd061d619cea2fc34ec8d9e6155dc65c9d68baff2c9931d895fafa`.
Запись `0x01` = BLE-MAC `FF:F2:93:A3:A5:A3`; калибровки `0x07/0x40..0x44`
и `0x11` стёрты (`0xFF`), то есть этот браслет работает на стоковых
дефолтах. Vtable восстановлен, real gate отвечает `02 01`.

Ниже — исходный план и точные команды (оставлены для повторения).

## Что читать

```
flash 0x1FFF000 .. 0x2000000   (NVMS id 2, "ble_platform")
```

Размер ровно `0x1000` (4 КБ). Это последний сектор 32-МиБ флеша; он не
пересекается ни со слотом A, ни со слотом B, ни со стоковым `Pp`.

## Команда

```sh
cd experiments/2026-12-02-qspi-read
python3 live_dump.py --stage dump --no-auth --execute \
    --addr 0x1FFF000 --length 0x1000 \
    --out /tmp/opencode/ble_platform.bin
```

Dry-run (ничего не подключает) уже проверен:

```
$ python3 live_dump.py --stage dump --addr 0x1FFF000 --length 0x1000 \
      --out /tmp/opencode/ble_platform.bin
dry run: stage dump; add --execute to run
```

`--no-auth` использует сохранённый токен `0x0032`; это тот же путь, которым
2 декабря были сделаны read-only дампы слота B и `Pp`.

## Почему это безопасно

- Операция только читает memory-mapped QSPI alias; флеш не пишется.
- `Pp`, слот A и слот B не затрагиваются.
- Нет DFU, нет перезагрузки, нет подтверждения уведомления об обновлении.
- RAM-запись — только уже проверенный overflow-хук `CH+0x120`, если его нет
  после перезагрузки. Если браслет не перезагружался с 2 декабря, хук ещё
  стоит и `--install` не нужен.

Если хук пропал (браслет перезагружался), сначала нужен
`--stage install --i-understand-ram-write`, а это отдельное разрешение:
это RAM-запись, хотя и та же, что уже проверялась.

## Что было выполнено

```
$ python3 live_dump.py --stage install --no-auth --execute \
      --i-understand-ram-write
overflow replies: 08 01
install probe 0x0: 50 70 00 00 ...   (Pp)

$ python3 live_dump.py --stage dump --no-auth --execute \
      --addr 0x1FFF000 --length 0x1000 --out /tmp/opencode/ble_platform.bin
0x1fff000+1016 ok ... 0x1ffffe0+32 ok
wrote ...: 4096 bytes, sha256=00462344...

$ python3 live_dump.py --stage restore --no-auth --execute
probe value=0x0: ['02 01']
real gate after restore: OPEN
```

## Что сделать с дампом

```sh
cd experiments/2026-12-03-nvms
python3 verify_map.py /tmp/opencode/payload.bin /tmp/opencode/ble_platform.bin
```

Он напечатает все 9 записей и состояние флага. Ожидаемая картина:

- `0x07`, `0x40..0x44` — committed (флаг `0x00`), значения 1–2 байта;
- `0x11` — committed, значение `0x00`/`0x01`;
- `0x01`, `0x80` — служебные.

Если флаг не ноль, CMAC штатно уйдёт на `0x32`/дефолты — это не поломка.

После подтверждения значений можно собрать `param`-блок с реальными
калибровками и повторить `test_full_boot.py` уже с ними.

## Что это не разрешает

- Не разрешает запись в раздел, `Pp` или слоты.
- Не разрешает загрузку stage-1-boot: для неё всё ещё нужен проверенный
  QSPI write HAL и подтверждённая копия CMAC.
