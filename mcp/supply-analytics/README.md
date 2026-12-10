# Сервер наличия материала к дате

Тонкий сервер только для чтения по эталону `mcp/templates/zip/streamable-http`.
Внутри: стандартный `sqlite3`, `mcp[cli]==1.16.0`.

Учебная SQLite — отдельный сервис [`mcp/synthetic-data/ipr4-supply`](../synthetic-data/ipr4-supply). В этот образ она не входит. Записи в источник нет: база открывается в режиме `mode=ro`, с `PRAGMA query_only` и авторизатором, который разрешает только чтение.

Код сервера: `server/`. Локально оба контейнера поднимает `docker-compose.yml` в этой папке.

## Инструмент

| Инструмент | Что читает |
|---|---|
| `check_material_availability` | остаток по всем складам и поставки с датой не позже `required_by` (YYYY-MM-DD) |

Ответ всегда один конверт: `status`, количества, даты, ссылки на строки и `user_answer` на русском.

`status`: `sufficient`, `expected_delivery`, `shortage`, `insufficient_data`, `error`.
Единицы: `kg`, `t`, `m`, `pcs`; пересчёт только `kg` ↔ `t`. Сумма в запрошенной единице.

## Переменные окружения

| Переменная | По умолчанию | Что задаёт |
|---|---|---|
| `SUPPLY_DB_PATH` | не задана | Локальный файл SQLite. Если задана, используется он, и `SUPPLY_DB_URL` не читается; файла нет — `status=error`, `reason=database_error`. |
| `SUPPLY_DB_URL` | в образе `http://10.0.15.21:18091/supply.sqlite` | Откуда скачать базу, если `SUPPLY_DB_PATH` не задана. Без обеих переменных — `status=error`. |
| `SUPPLY_DB_CACHE` | `/tmp/supply-analytics` | Каталог, куда скачивается `supply.sqlite`. Файл качается при первом вызове и дальше не обновляется, пока лежит в кэше: свежая база — только после перезапуска контейнера или удаления файла. |
| `PORT` | `8080` | Порт сервера. |

Код: `server/src/supply_analytics_mcp/db.py` (`resolve_database_path`, `connect_readonly`), `server.py`. Compose в этой папке задаёт `SUPPLY_DB_URL=http://synthetic-data:8090/supply.sqlite`.

## Запуск

Локально, сервер и учебные данные вместе:

```powershell
cd AppFactory/mcp/supply-analytics
docker compose up --build -d
```

Сервер: `http://127.0.0.1:18082/mcp`. Данные: `http://127.0.0.1:18091/supply.sqlite`.

Маршрута `GET /ping` у сервера нет. Когда backend AppFactory сам запускает контейнер, он опрашивает `/ping` и сам `/mcp` и считает контейнер готовым по любому ответу с кодом ниже 500, в том числе по 404 (`ExternalMCPServerManager` в `src/sandbox/external_mcp_manager.py`), так что `/ping` не обязателен.

Как образ развёрнут на стендах, конфигурация репозитория не описывает: ни workflow, ни compose для стенда в `main` нет.

## Smoke

Когда compose из раздела «Запуск» поднят, из `server/` (на хосте нужен пакет `mcp`):

```powershell
cd AppFactory/mcp/supply-analytics/server
pip install -r requirements.txt
python scripts/smoke.py
```

Скрипт ходит на `http://127.0.0.1:18082/mcp`, проверяет, что инструмент ровно один, и спрашивает 100 kg `MAT-PLATE-01` к `2026-10-01`; ожидает `status=sufficient`. Успех — строка `smoke_ok ...`, ошибка — код выхода `1`.

## Регистрация в AppFactory

Пути те же, что у шаблона [`mcp/templates/zip/streamable-http`](../templates/zip/streamable-http/README.md): образ слушает `8080`, путь `/mcp`, транспорт Streamable HTTP. Варианты (Import from ZIP, Docker-образ, удалённый URL) и ограничения адресов — в [индексе шаблонов](../templates/README.md).

## Тесты

```powershell
cd AppFactory/mcp/supply-analytics/server
pip install -r requirements.txt pytest
$env:PYTHONPATH = "$pwd/src"
python -m pytest tests
```

Тесты сами создают учебную базу во временной папке. Генератор подключается из `mcp/synthetic-data/ipr4-supply`.
