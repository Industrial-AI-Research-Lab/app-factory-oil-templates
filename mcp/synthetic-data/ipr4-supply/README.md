# Учебная SQLite снабжения

Сервис собирает файл при сборке образа (`RUN python /app/generate.py --out /data/supply.sqlite`, `SEED=20260925` в `generate.py`) и отдаёт его по HTTP.
Сервер инструментов [`mcp/supply-analytics`](../../supply-analytics/README.md) скачивает его к себе и хранит только в кэше.

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `DATA_PORT` | `8090` | Порт HTTP-службы. |
| `DATA_DIR` | в образе `/data`, без образа — `data/` рядом с `serve.py` | Каталог с `supply.sqlite`; без файла служба не стартует. |

Compose в `mcp/supply-analytics` публикует порт как `18091`. Маршрута `/ping` нет; проверка живости — `GET /supply.sqlite`.

| Адрес | Что это |
|---|---|
| `GET /supply.sqlite` | синтетическая база: склады, остатки, единицы, поставки |
| POST, PUT, PATCH, DELETE | отказ 405 |

Таблицы: `units`, `unit_conversions`, `materials`, `warehouses`, `stock`, `expected_deliveries`.
Пересчёт единиц: только `kg` ↔ `t`.

### Контрольные материалы

| Код | Что это | Базовая единица |
|---|---|---|
| `MAT-PLATE-01` | стальной лист | kg |
| `MAT-PIPE-02` | труба | m |
| `MAT-VALVE-03` | задвижка | pcs |
| `MAT-GASKET-04` | прокладка | pcs |
| `MAT-EMPTY-05` | муфта без запаса | pcs |
| `MAT-CABLE-06` | кабель | m |
| `MAT-STEEL-07` | пруток, для пересчёта kg/t | kg |
| `MAT-BOLT-08` | болт, две поставки до даты | pcs |
| `MAT-NONE-09` | материал без строк остатка | pcs |

### Контрольные остатки

| Строка | Материал | Склад | Количество |
|---|---|---|---|
| `STK-001` | `MAT-PLATE-01` | `WH-NORTH` | 100 kg |
| `STK-002` | `MAT-PLATE-01` | `WH-SOUTH` | 50 kg |
| `STK-003` | `MAT-PIPE-02` | `WH-NORTH` | 10 m |
| `STK-004` | `MAT-VALVE-03` | `WH-SOUTH` | 2 pcs |
| `STK-005` | `MAT-GASKET-04` | `WH-NORTH` | 0 pcs |
| `STK-006` | `MAT-EMPTY-05` | `WH-NORTH` | 0 pcs |
| `STK-007` | `MAT-CABLE-06` | `WH-SOUTH` | 100 m |
| `STK-008` | `MAT-STEEL-07` | `WH-NORTH` | 500 kg |
| `STK-009` | `MAT-BOLT-08` | `WH-NORTH` | 10 pcs |

### Контрольные поставки

| Строка | Материал | Количество | Дата |
|---|---|---|---|
| `DLV-001` | `MAT-PIPE-02` | 40 m | 2026-09-20 |
| `DLV-002` | `MAT-VALVE-03` | 20 pcs | 2026-10-15 |
| `DLV-003` | `MAT-GASKET-04` | 5 pcs | 2026-10-01 |
| `DLV-004` | `MAT-BOLT-08` | 100 pcs | 2026-09-14 |
| `DLV-005` | `MAT-BOLT-08` | 30 pcs | 2026-10-01 |

`MAT-UNKNOWN` в таблицах нет. Каталог шире контрольных строк: 4009 материалов, 50 складов.

Генератор — `generate.py`. Он входит в образ этого сервиса и запускается при его сборке; в образ сервера инструментов он не входит.
