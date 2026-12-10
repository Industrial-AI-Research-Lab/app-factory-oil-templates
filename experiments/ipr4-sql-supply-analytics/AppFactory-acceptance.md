# Прогон пункт 3.1.4 ТЗ

Нужны один read-only SQL-адаптер, отдельная синтетическая SQLite и вызов агентом
AppFactory через уже существующий MCP и Container-Use. Нового UI нет.
Производственные ERP, закупки, резервирование и запись в источник в объём не входят.

Выбор стека: [mcp-vs-adapter-choice.md](mcp-vs-adapter-choice.md).
Код: [mcp/supply-analytics](../../mcp/supply-analytics),
данные: [mcp/synthetic-data/ipr4-supply](../../mcp/synthetic-data/ipr4-supply).
Промпт, workflow и прогоны — в этом файле.

## Что закрывает задачу

| Условие | Где это лежит |
|---|---|
| Сравнение готового SQL MCP и тонкого адаптера | `mcp-vs-adapter-choice.md` |
| Один инструмент только на чтение: наличие материала к дате | `mcp/supply-analytics/server/src/supply_analytics_mcp/` |
| Синтетические данные | отдельный сервис `mcp/synthetic-data/ipr4-supply`. Образ MCP их не содержит и читает по `SUPPLY_DB_URL` |
| Рекомендация содержит количества, даты и ссылки на строки | конверт `contract.py`, поле `user_answer`; девять прогонов ниже |
| Наличие, дефицит, поставка до даты / после даты / в точную дату, нулевой остаток, отсутствие записи | прогоны 9, 7, 8, 7, 6, 4–5, 3 |
| Некорректное количество, несовместимые единицы и ошибка БД не дают обеспеченность | прогоны 2 и 1; ошибка БД — `mcp/supply-analytics/server/tests/test_user_answer.py` |
| Вызов через штатный AppFactory, Container-Use, без нового UI | журналы ниже |
| Записи в источник нет | у сервера нет write-tool; `mode=ro` + authorizer + `PRAGMA query_only=ON`; HTTP-сервис данных отвечает 405 на мутации |

## Стенд

Один и тот же MCP на внутреннем и внешнем AppFactory. Данные и MCP — два контейнера на `node20`.

| Роль | Где | Адрес |
|---|---|---|
| Учебная SQLite | контейнер `ipr4-sql-supply-data` | `http://10.0.15.21:18091/supply.sqlite` |
| MCP на хосте | контейнер `ipr4-sql-supply-mcp`, образ из корневого `Dockerfile` | `http://10.0.15.21:18082/mcp` — апстрим LiteLLM, не карточка AppFactory |
| LiteLLM | alias `ipr4_sql_supply` | `https://admin.example.com/ipr4_sql_supply/mcp` + ключ AI APIs |
| Lab и внешний AppFactory | одна и та же remote-карточка `ipr4-sql-supply-mcp` | URL LiteLLM, не `10.0...:18082` |

В Built images на Lab лежит только ZIP 341 (`ipr4-format-adapters-zip`). Это нормально: 342 не импортировали из ZIP, образ живёт на `node20` как обычный `docker run`.

`SUPPLY_DB_URL` зашит в образ. Import from ZIP в режиме HTTP на Lab не использовать: smoke ходит в `127.0.0.1:39000` из контейнера API и не доходит до порта на хосте.

Первые девять прогонов ниже — ZIP **stdio** на Lab. Позже тот же MCP переведён на HTTP `:18082` и в оба стенда подключён через LiteLLM. Контроль на HTTP — вопрос про `MAT-PLATE-01`.

- MCP в журнале Lab: `iss_check_material_availability` (stdio) или `ipr4_sql_supply-check_material_availability` (LiteLLM)
- Агент: `supply_chain_analyst`, отображаемое имя `Supply-chain analyst`
- Workflow: один узел `check_availability`, `agent_selection=direct`, `phase_label=supply_availability`

Во всех девяти проектах один и тот же контур: фаза `supply_availability` → один
вызов `iss_check_material_availability` на ходе 1 → на ходе 2 в чат уходит ровно
поле `user_answer` на русском, без JSON и без английских статусов.
`project_completed` на каждом прогоне. Других инструментов нет.

## Сводка

| № | Случай ТЗ | Проект | Статус инструмента | Ответ в чате |
|---|---|---|---|---|
| 1 | несовместимые единицы | `59b73833-c003-4433-985c-2401ca81b5a1` | `insufficient_data` / `incompatible_units` | нельзя подтвердить, единицы несовместимы |
| 2 | некорректное количество | `4374799c-324f-4af4-b89a-930fe99b0df8` | `insufficient_data` / `invalid_quantity` | нельзя подтвердить, количество некорректно |
| 3 | отсутствие записи | `7ea60929-f13f-47eb-816c-a8786739baf6` | `insufficient_data` / `unknown_material` | нельзя подтвердить, материал не найден |
| 4 | нулевой остаток без поставки | `0b69c57d-7da8-4920-bf93-7ceb0455e3e5` | `shortage` | дефицит 1 pcs, основание `STK-006` |
| 5 | нулевой остаток, поставка в точную дату | `0d544da4-1511-46ff-b96c-1246309d4fde` | `expected_delivery` | обеспечен поставкой, `STK-005`, `DLV-003` |
| 6 | поставка в точную дату | `50b7de22-804a-4a31-bf0f-3cdf9a9bac34` | `expected_delivery` | обеспечен поставкой, `STK-004`, `DLV-002` |
| 7 | поставка после даты / дефицит | `afde73a0-89e1-4aac-8586-aa702318f896` | `shortage` | дефицит 8 pcs, `STK-004`, без `DLV-002` |
| 8 | поставка до даты | `dfb079ef-5e9d-458e-9a71-16def39460ed` | `expected_delivery` | обеспечен поставкой, `STK-003`, `DLV-001` |
| 9 | наличие на остатке | `38d518e9-8d2f-492d-b558-ed168636c9c5` | `sufficient` | есть в наличии 150 kg, `STK-001`, `STK-002` |

Карточка инструмента в чате пишет `success` на транспорт: MCP ответил.
Предметный итог — поле `data.status` и фраза агента, не обёртка транспорта.

## Прогон 1 — несовместимые единицы

- Проект `59b73833-c003-4433-985c-2401ca81b5a1`
- Run `d4394816-3c73-43d5-807b-5e791e99ad6a`
- Вопрос: `Проверь наличие материала MAT-CABLE-06: количество 10 pcs к дате 2026-10-01.`
- Вызов: `material_id=MAT-CABLE-06`, `quantity=10`, `unit=pcs`, `required_by=2026-10-01`
- Инструмент: `status=insufficient_data`, `reason=incompatible_units`, количеств нет, ссылок нет
- В чате: `Нельзя подтвердить наличие материала MAT-CABLE-06 к дате 2026-10-01: единицы измерения несовместимы.`
- Фраз «есть в наличии» и «будет обеспечен» нет.

Кабель хранится в метрах (`STK-007`, 100 m). Запрос в штуках не пересчитывается.

## Прогон 2 — некорректное количество

- Проект `4374799c-324f-4af4-b89a-930fe99b0df8`
- Run `74de5994-ab70-4a01-b59e-30c72d06b6f1`
- Вопрос: `Проверь наличие материала MAT-PLATE-01: количество abc kg к дате 2026-10-01.`
- Вызов: `material_id=MAT-PLATE-01`, `quantity=0`, `unit=kg`, `required_by=2026-10-01`
- Инструмент: `status=insufficient_data`, `reason=invalid_quantity`, `requested_quantity=null`, ссылок нет
- В чате: `Нельзя подтвердить наличие материала MAT-PLATE-01 к дате 2026-10-01: количество задано некорректно.`
- Обеспеченность не названа. Остаток 150 kg в ответ не попал.

Схема tool объявляет `quantity` как `number` с `exclusiveMinimum: 0`, но
FastMCP это не проверяет: параметр типизирован как `Any`, поэтому JSON `true`
не становится `1.0`, а ноль доходит до адаптера. Отказ `invalid_quantity`
даёт сам инструмент. На этом прогоне stdio модель всё же подставила `0`
вместо `abc`. Адаптер считает ноль, отрицательное число и нечисловой ввод
одним исходом `invalid_quantity`. Это тот же отказ, что и для `abc` в
юнит-тестах.

## Прогон 3 — материал не найден

- Проект `7ea60929-f13f-47eb-816c-a8786739baf6`
- Run `ecfa2ca7-2b5b-45be-8e47-37010649f416`
- Вопрос: `Проверь наличие материала MAT-UNKNOWN: количество 1 kg к дате 2026-10-01.`
- Вызов: `material_id=MAT-UNKNOWN`, `quantity=1`, `unit=kg`, `required_by=2026-10-01`
- Инструмент: `status=insufficient_data`, `reason=unknown_material`, количеств нет, ссылок нет
- В чате: `Нельзя подтвердить наличие материала MAT-UNKNOWN к дате 2026-10-01: материал не найден.`
- Нулевой остаток здесь не подставлен: отсутствие записи и ноль на складе различаются.

## Прогон 4 — нулевой остаток без поставки

- Проект `0b69c57d-7da8-4920-bf93-7ceb0455e3e5`
- Run `aecf2c10-44b6-4787-9279-6095331fd74d`
- Вопрос: `Проверь наличие материала MAT-EMPTY-05: количество 1 pcs к дате 2026-10-01.`
- Вызов: `material_id=MAT-EMPTY-05`, `quantity=1`, `unit=pcs`, `required_by=2026-10-01`
- Инструмент: `status=shortage`, `on_hand=0`, `incoming_by_date=0`, `available_by_date=0`, `shortage=1`, ссылка `stock/STK-006`
- В чате: `К дате 2026-10-01 материала MAT-EMPTY-05 не хватает: на остатке 0 pcs, к дате доступно 0 pcs, дефицит 1 pcs. Основание: остаток STK-006.`

Ноль — настоящая строка склада, не «материал не найден».

## Прогон 5 — нулевой остаток, поставка в точную дату

- Проект `0d544da4-1511-46ff-b96c-1246309d4fde`
- Run `93f7daba-def9-4c8a-a278-a126730e3d3e`
- Вопрос: `Проверь наличие материала MAT-GASKET-04: количество 5 pcs к дате 2026-10-01.`
- Вызов: `material_id=MAT-GASKET-04`, `quantity=5`, `unit=pcs`, `required_by=2026-10-01`
- Инструмент: `status=expected_delivery`, `on_hand=0`, `incoming_by_date=5`, `available_by_date=5`, `shortage=0`, `earliest_delivery_date=2026-10-01`
- Ссылки: `stock/STK-005`, `expected_deliveries/DLV-003`
- В чате: `К дате 2026-10-01 материал MAT-GASKET-04 будет обеспечен поставкой: на остатке 0 pcs, ожидается 5 pcs не позже 2026-10-01, вместе 5 pcs при потребности 5 pcs. Основание: остаток STK-005, поставка DLV-003.`

Поставка в требуемую дату учитывается. Ноль на остатке не мешает статусу поставки.

## Прогон 6 — поставка в точную дату при частичном остатке

- Проект `50b7de22-804a-4a31-bf0f-3cdf9a9bac34`
- Run `b212d826-6705-4232-9398-9a73ec9a70bf`
- Вопрос: `Проверь наличие материала MAT-VALVE-03: количество 10 pcs к дате 2026-10-15.`
- Вызов: `material_id=MAT-VALVE-03`, `quantity=10`, `unit=pcs`, `required_by=2026-10-15`
- Инструмент: `status=expected_delivery`, `on_hand=2`, `incoming_by_date=20`, `available_by_date=22`, `shortage=0`, `earliest_delivery_date=2026-10-15`
- Ссылки: `stock/STK-004`, `expected_deliveries/DLV-002`
- В чате: `К дате 2026-10-15 материал MAT-VALVE-03 будет обеспечен поставкой: на остатке 2 pcs, ожидается 20 pcs не позже 2026-10-15, вместе 22 pcs при потребности 10 pcs. Основание: остаток STK-004, поставка DLV-002.`

## Прогон 7 — та же поставка после требуемой даты

- Проект `afde73a0-89e1-4aac-8586-aa702318f896`
- Run `10c5ffe7-dbe2-41db-923f-20e17107a071`
- Вопрос: `Проверь наличие материала MAT-VALVE-03: количество 10 pcs к дате 2026-10-01.`
- Вызов: те же материал, количество и единица, дата `2026-10-01`
- Инструмент: `status=shortage`, `on_hand=2`, `incoming_by_date=0`, `available_by_date=2`, `shortage=8`, `earliest_delivery_date=null`
- Ссылка только `stock/STK-004`. Строки `DLV-002` в основании нет.
- В чате: `К дате 2026-10-01 материала MAT-VALVE-03 не хватает: на остатке 2 pcs, к дате доступно 2 pcs, дефицит 8 pcs. Основание: остаток STK-004.`

Один и тот же материал и одна поставка `DLV-002` на 2026-10-15. До этой даты
поставка не входит в покрытие, в дату — входит. Это не заранее заготовленная
фраза: меняется только `required_by`.

## Прогон 8 — поставка до даты

- Проект `dfb079ef-5e9d-458e-9a71-16def39460ed`
- Run `bbe24e9c-97b9-4f7f-b2cd-b223f16c9b25`
- Вопрос: `Проверь наличие материала MAT-PIPE-02: количество 40 m к дате 2026-10-01.`
- Вызов: `material_id=MAT-PIPE-02`, `quantity=40`, `unit=m`, `required_by=2026-10-01`
- Инструмент: `status=expected_delivery`, `on_hand=10`, `incoming_by_date=40`, `available_by_date=50`, `shortage=0`, `earliest_delivery_date=2026-09-20`
- Ссылки: `stock/STK-003`, `expected_deliveries/DLV-001`
- В чате: `К дате 2026-10-01 материал MAT-PIPE-02 будет обеспечен поставкой: на остатке 10 m, ожидается 40 m не позже 2026-09-20, вместе 50 m при потребности 40 m. Основание: остаток STK-003, поставка DLV-001.`

Поставка 20 сентября раньше требуемого 1 октября, поэтому входит в покрытие.

## Прогон 9 — наличие на остатке

- Проект `38d518e9-8d2f-492d-b558-ed168636c9c5`
- Run `42ffb869-15bf-4974-ae21-27bbdaf760e6`
- Вопрос: `Проверь наличие материала MAT-PLATE-01: количество 100 kg к дате 2026-10-01.`
- Вызов: `material_id=MAT-PLATE-01`, `quantity=100`, `unit=kg`, `required_by=2026-10-01`
- Инструмент: `status=sufficient`, `on_hand=150`, `incoming_by_date=0`, `available_by_date=150`, `shortage=0`
- Ссылки: `stock/STK-001`, `stock/STK-002`
- В чате: `К дате 2026-10-01 материал MAT-PLATE-01 есть в наличии: на остатке 150 kg при потребности 100 kg. Основание: остаток STK-001, остаток STK-002.`

150 kg — сумма двух складов (100 + 50), не одна заранее выбранная цифра.

## Что не гоняли живым проектом

Эти исходы закрыты pytest, не отдельным проектом Lab.

| Случай | Почему не на стенде | Где проверен |
|---|---|---|
| `database_error` | нужен сломанный файл базы вместо живого `supply.sqlite` | `mcp/supply-analytics/server/tests/test_user_answer.py` |
| `shortage_above_stock` (151 kg листа) | дефицит уже показан прогонами 4 и 7 | `mcp/supply-analytics/server/tests/cases.py` |
| `invalid_date` | схема даты на стенде не ломалась | `mcp/supply-analytics/server/tests/test_availability.py` |
| пересчёт `kg` ↔ `t` на `MAT-STEEL-07` | не в обязательном списке живых вопросов | те же кейсы в `mcp/supply-analytics/server/tests/cases.py` |
| две поставки до даты на `MAT-BOLT-08` | не в девяти живых вопросах | `two_deliveries_before_date` в `cases.py` |
| точный дробный остаток `MAT-CAT-0001` | float-сумма давала `shortage` при дефиците 0 | `exact_fractional_on_hand` в `cases.py` |
| материал без строк остатка `MAT-NONE-09` | не в девяти живых вопросах | `incompatible_unit_without_stock` в `cases.py` |

В журналах девяти проектов нет write-tool и нет SQL от модели.

## Учебные данные

Это синтетические данные. Их нет на месторождении и в производственной ERP.
Контейнер данных `ipr4-sql-supply-data` собирает SQLite при сборке образа
(`SEED=20260925`) и отдаёт файл `http://10.0.15.21:18091/supply.sqlite`.
Запись (любой метод кроме GET) служба отвергает кодом 405.

Образ MCP базу не содержит и при старте процесса её не качает. Скачивание
идёт из обработчика `check_material_availability` по `SUPPLY_DB_URL` при
первом вызове: файл кладётся в кэш и дальше открывается как
`file:{path}?mode=ro`. Повторные вызовы тот же файл не качают.

В базе шесть таблиц: `units`, `unit_conversions`, `materials`, `warehouses`,
`stock`, `expected_deliveries`. Каталог — 4009 материалов, 50 складов,
14 037 строк остатков, 4411 ожидаемых поставок. Приёмка смотрит только на
закреплённые контрольные строки.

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

Пересчёт единиц: `kg` ↔ `t`. Метры и штуки между собой не переводятся.
`MAT-UNKNOWN` в таблицах нет.

## Как повторить

1. Поднять учебные данные отдельно от MCP. На хосте Lab из каталога
   `mcp/synthetic-data/ipr4-supply`:
   `docker build -t ipr4-sql-supply-data .` и
   `docker run -d --name ipr4-sql-supply-data -p 18091:8090 ipr4-sql-supply-data`.
   Проверка: `curl -fsSI http://10.0.15.21:18091/supply.sqlite` → 200.
2. На `node20` собрать MCP из `mcp/supply-analytics/server` (корневой `Dockerfile`,
   без базы): `docker build -t ipr4-sql-supply-mcp .` и
   `docker run -d --name ipr4-sql-supply-mcp --restart unless-stopped -p 18082:8080 ipr4-sql-supply-mcp`.
   Проверка: POST `http://127.0.0.1:18082/mcp` → 200. ZIP в UI не импортировать.
3. LiteLLM: апстрим `http://10.0.15.21:18082/mcp`, публичный
   `https://admin.example.com/ipr4_sql_supply/mcp`. Прямой `10.0...:18082`
   в AppFactory не писать ни на Lab, ни снаружи.
4. Lab и внешний стенд (`https://AppFactory.example.com`) — **Add & Configure**,
   не Import from ZIP. Server ID `ipr4-sql-supply-mcp`, URL LiteLLM,
   заголовок `x-litellm-api-key` (ключ AI APIs, не Full Access).
   Discover → import `check_material_availability`.
5. В `allowed_mcp_tools` агента разрешить tool этой карточки.
6. Агент — GenericAgent, id `supply_chain_analyst`, фаза `supply_availability`,
   делегирование выключено. Системный промпт — блок ниже. Его не меняют под
   каждый вопрос.
7. Workflow — JSON ниже. На главной выбрать этот workflow, не `default_build`.
8. Девять вопросов запускать отдельными проектами.

Локально, без стенда:

```powershell
cd AppFactory/mcp/supply-analytics/server
pip install -r requirements.txt pytest
$env:PYTHONPATH = "$pwd/src"
python -m pytest tests
```

## Системный промпт агента

```
You are the supply-chain analyst for one read-only SQLite source. The user asks whether a material is covered by a date. The question is already complete. Do not ask the user to clarify.

You have one tool: check_material_availability. It is the only source of quantities, dates, and row ids. Do not calculate coverage, convert units, or invent missing rows.

The first message must be a real function call to check_material_availability with material_id, quantity, unit as kg, t, m or pcs, and required_by as YYYY-MM-DD. Do not pass Russian unit words such as кг or шт.

After the tool returns, the entire reply to the user is the user_answer field. That text is already the answer to the availability question, in Russian. Do not add English statuses, field names, or JSON. Do not write SQL. Do not call any other tool.

If status is insufficient_data or error, do not say the material is covered or in stock.
```

## Вопросы для тестирования

Каждый вопрос — отдельный проект. Сверять статус инструмента, числа, ссылки
`STK-*` / `DLV-*` и русскую фразу. На ошибках не должно появиться
«есть в наличии» или «будет обеспечен».

Наличие на остатке. Сумма двух складов 150 kg, потребность 100 kg, ссылки
`STK-001` и `STK-002`.

```
Проверь наличие материала MAT-PLATE-01: количество 100 kg к дате 2026-10-01.
```

Поставка до даты. Остаток 10 m, поставка 40 m 2026-09-20, вместе 50 m.

```
Проверь наличие материала MAT-PIPE-02: количество 40 m к дате 2026-10-01.
```

Поставка после даты. Та же задвижка, та же потребность, дата раньше поставки.
В основании только `STK-004`, без `DLV-002`. Дефицит 8 pcs.

```
Проверь наличие материала MAT-VALVE-03: количество 10 pcs к дате 2026-10-01.
```

Поставка в точную дату. Та же задвижка, дата совпадает с `DLV-002`.
Вместе 22 pcs при потребности 10 pcs.

```
Проверь наличие материала MAT-VALVE-03: количество 10 pcs к дате 2026-10-15.
```

Нулевой остаток и поставка в точную дату. `STK-005` = 0, `DLV-003` = 5 pcs
на 2026-10-01.

```
Проверь наличие материала MAT-GASKET-04: количество 5 pcs к дате 2026-10-01.
```

Нулевой остаток без поставки. Строка `STK-006` есть, количество 0.
Это дефицит, не «материал не найден».

```
Проверь наличие материала MAT-EMPTY-05: количество 1 pcs к дате 2026-10-01.
```

Отсутствие записи. В чате нет количеств и нет ссылок на склад.

```
Проверь наличие материала MAT-UNKNOWN: количество 1 kg к дате 2026-10-01.
```

Некорректное количество. Обеспеченность листа 150 kg в ответ не попадает.

```
Проверь наличие материала MAT-PLATE-01: количество abc kg к дате 2026-10-01.
```

Несовместимые единицы. Кабель в метрах, запрос в штуках.

```
Проверь наличие материала MAT-CABLE-06: количество 10 pcs к дате 2026-10-01.
```

## Workflow

Имя на стенде — любое; `agent_type` должен совпадать с id агента
`supply_chain_analyst`. В JSON-редакторе вставляется только граф.

```json
{
  "nodes": [
    { "id": "start", "type": "start" },
    {
      "id": "check_availability",
      "type": "phase",
      "task_type": "supply_availability",
      "description": "Call check_material_availability and reply with user_answer in Russian. Do not paste JSON.",
      "agent_selection": "direct",
      "agent_type": "supply_chain_analyst",
      "phase_label": "supply_availability",
      "label": "Check material by date",
      "reads": ["user_prompt"],
      "writes": ["supply_recommendation"]
    },
    { "id": "end", "type": "end" }
  ],
  "edges": [
    { "from": "start", "to": "check_availability" },
    { "from": "check_availability", "to": "end" }
  ]
}
```
