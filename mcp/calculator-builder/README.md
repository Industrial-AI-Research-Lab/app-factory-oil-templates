# Конструктор MCP-калькуляторов

Пользователь описывает расчёт обычными словами. Внешний LLM-агент читает
`get_builder_spec`, пишет Python и передаёт пакет в `build_calculator`.
Конструктор проверяет код в отдельном контейнере и возвращает подписанную
ссылку на ZIP с самостоятельным MCP-сервером, Dockerfile и зависимостями.
Внутри конструктора LLM нет. HTML и автоматическое развёртывание результата
в AppFactory не входят в его функции.

Это отдельный сервис: backend/frontend AppFactory и старый `well-pad-monitoring`
для его использования менять не требуется. Агентам нужны импортированные
MCP-инструменты, доступная модель и workflow.

## Запуск

Нужен Docker с Linux-контейнерами. Из корня репозитория в PowerShell 7.6:

```powershell
$ErrorActionPreference = 'Stop'
$config = 'mcp/calculator-builder/.env.local'
if (-not (Test-Path -LiteralPath $config)) {
    $secret = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    @("BUILDER_S3_ACCESS_KEY=calculatorlocal", "BUILDER_S3_SECRET_KEY=$secret") | Set-Content $config
}
docker build -t calculator-runtime:1 mcp/calculator-builder/server/templates
if ($LASTEXITCODE -ne 0) { throw 'Runtime image build failed' }
docker compose --env-file mcp/calculator-builder/.env.local -f mcp/calculator-builder/docker-compose.yml up -d --build
if ($LASTEXITCODE -ne 0) { throw 'Builder startup failed' }
& ./mcp/calculator-builder/scripts/wait_ping.ps1 -Uri http://127.0.0.1:18085/ping
```

Скрипт ждёт ответа `/ping = ok` до 60 секунд и завершает блок ошибкой, если
сервер не готов. Это проверка доступности HTTP, а не вычислений калькулятора.
MCP endpoint — `http://127.0.0.1:18085/mcp`, MinIO — `19000`,
консоль MinIO — `19001`. Первая сборка загружает зависимости, включая CPU PyTorch.
Для bash используйте те же команды Docker, заменив `${PWD}` на `$PWD`,
и соединяйте зависимые шаги через `&&` вместо проверок PowerShell с `throw`.
Ожидание HTTP запускайте через `pwsh -NoProfile -File mcp/calculator-builder/scripts/wait_ping.ps1 -Uri http://127.0.0.1:18085/ping`.
Подготовьте файл с двумя переменными `BUILDER_S3_ACCESS_KEY` и
`BUILDER_S3_SECRET_KEY`. Не публикуйте этот файл; `.env.local` и `out/` игнорируются Git.

Конструктор имеет доступ к Docker socket: запускайте его как доверенный
операторский сервис. Встроенной аутентификации нет; Compose публикует порты
только на loopback. Присланный Python проверяется в отдельном контейнере без сети,
socket и host mounts. Готовый калькулятор разворачивается отдельно.

[Подробное руководство](../../handbook/how-to/calculator-builder.md) содержит
контракт, лимиты, работу с подписанными ссылками, четыре готовых примера и тесты.
Исходники конструктора — `server/src/calculator_builder/`, каркас результата —
`server/templates/`, примеры — `examples/`.

## Подготовка AppFactory на другом стенде

1. Поднимите AppFactory по [инструкции локальной разработки](../../handbook/getting-started/local-development.md).
   Для локальных тестов используйте `root@local.test` и свои локальные credentials;
   паролей и данных конкретного стенда в примерах нет. LLM нужна только агенту AppFactory.
2. Через [Discover / Import](../../handbook/how-to/create-mcp-tool.md) зарегистрируйте
   конструктор как HTTP Streamable MCP. Для backend в Docker Desktop адрес:
   `http://host.docker.internal:18085/mcp`. На Linux используйте адрес, достижимый
   из backend-контейнера; `localhost` внутри него относится к самому backend.
   Для локальных endpoint backend требует `EXTERNAL_MCP_ALLOW_LOCAL_ENDPOINTS=true`.
3. Импортируйте `get_builder_spec` и `build_calculator`. В примерах их ID —
   `cbl_get_builder_spec` и `cbl_build_calculator`. Если импорт присвоил другие ID,
   замените их в `allowed_mcp_tools` и тексте промпта агента в bundle.
4. В настройках соединения задайте timeout минимум 300 секунд для короткого демо.
   Полный бюджет сборки по умолчанию — 600 секунд: для него потолок tenant и timeout
   клиента должны быть выше этого значения с запасом на очистку.
   В API соединения используются секунды (`timeout_seconds`), в Cursor JSON —
   миллисекунды. Проверьте сохранённое значение у инструментов.
5. Откройте Config Bundle, выберите нужный tenant и импортируйте
   [AppFactory-builder.json](examples/AppFactory-builder.json), сначала Dry run, затем Apply.
   Файл содержит `version` и `items`; для API оберните его в
   `{"bundle": <содержимое файла>, "target_tenant_id": "<ваш tenant>"}`.
   Маршруты: `POST /api/admin/config-bundle/dry-run` и `/apply`.
   Имена объектов фиксированы: перед Apply проверьте план обновления совпавших имён.
6. В bundle у агента указана модель `openrouter/openai/gpt-4.1-mini`.
   Выберите доступную на вашем стенде модель с вызовом инструментов.
   Проверенные прогоны использовали Run model `openai/gpt-4.1-mini` с принудительным
   выбором модели; конкретный идентификатор зависит от вашего LLM gateway.

На удалённом Docker-хосте настройте `BUILDER_S3_PUBLIC_ENDPOINT` на адрес MinIO/S3,
доступный получателю ZIP. Стандартный `http://127.0.0.1:19000` подходит для браузера
на этом компьютере. Для весов настройте `MODEL_ALLOWED_ORIGINS` на точные доверенные
origin; обычно нужен HTTPS. Локальное HTTP-исключение уже задано в Compose.
Подписанные ссылки на веса должны быть доступны именно контейнеру конструктора.

## Агенты и workflow

Каждый bundle создаёт одного `GenericAgent` и один статический workflow:
`start → calculate → end`. Фаза читает `user_prompt`, напрямую выбирает своего
агента и сохраняет ответ в `output_save_key`. Делегирования нет. Агенту разрешены
только перечисленные MCP-инструменты; `allowed_tools` пуст.

| Bundle / workflow | Назначение | MCP-инструменты в проверенном демо |
|---|---|---|
| [AppFactory-builder.json](examples/AppFactory-builder.json) / `calculator_builder_demo` | Создать ZIP по запросу | `cbl_get_builder_spec`, `cbl_build_calculator` |
| [AppFactory-ppd.json](examples/AppFactory-ppd.json) / `ppd_energy_compare_demo` | Сравнить энергозатраты КНС | `peb_get_calculator_spec`, `peb_calculate_energy_costs` |
| [AppFactory-dupuit.json](examples/AppFactory-dupuit.json) / `generated_calculator_demo` | Сравнить формулу Дюпюи и синтетическую модель | `gdl_get_calculator_spec`, `gdl_calculate`, `gdl_predict` |

Полные системные промпты находятся в `system_prompt` каждого bundle. Конструкторный
агент обязан сначала прочитать контракт, самостоятельно написать код, передать
его в сборку и вернуть ссылку только из ответа инструмента. Агент ППД переводит
рабочие единицы в контракт инструмента и объясняет результат инженеру.
Агент Дюпюи вызывает оба метода и указывает ограничения синтетической модели.

Импортируйте bundles потребителей после подключения соответствующих MCP.
При новой генерации LLM может выбрать другие имена методов и входов. Сверьте
`get_calculator_spec` и замените ID инструментов в bundle потребителя на фактические.
Это воспроизводимый сценарий, а не гарантия побайтово одинакового кода от LLM.

## Демо 1: инженер ППД создаёт калькулятор КНС

Создайте проект с workflow `calculator_builder_demo`, режимом `auto` и запросом
из [ppd-request.txt](examples/ppd-request.txt). Полный текст можно вставить без правок:

> Я инженер по поддержанию пластового давления. На кустовой насосной станции
> обсуждаем увеличение закачки воды. Нужен простой калькулятор для предварительной
> оценки затрат на электроэнергию: сравнивать текущий и планируемый режимы,
> а потом подставлять другие значения.
>
> Сейчас закачиваем 1200 м³/сут, рассматриваем 1500 м³/сут. Давление перед насосом
> 0,5 МПа, после насоса 14 МПа. Для предварительной оценки суммарный КПД насоса
> и электродвигателя принимаем 72%. Работаем круглосуточно, электроэнергия стоит
> 6,50 руб./кВт·ч. Месяц считаем за 30 суток.
>
> Хочу видеть по каждому режиму потребляемую мощность, расход электроэнергии
> и её стоимость за сутки и месяц, затраты на кубометр закачанной воды и разницу
> между режимами. Чтобы коллега мог пользоваться калькулятором, подпиши привычные
> единицы измерения и объясни, какие допущения влияют на точность. При вводе новых
> параметров ошибочные значения нужно замечать, а не молча считать.
>
> Это учебные данные; задача — сравнение энергозатрат при заданном давлении,
> не подбор насоса и не рекомендация повышать закачку.

В журнале должны быть реальные вызовы `get_builder_spec` и `build_calculator`,
ответ `status=ready` и `verification.status=passed`. Проверьте единицы,
допущения, Python и `example` в ZIP: smoke-проверка не подтверждает инженерную
корректность формул. Сам статус проекта `completed` не доказывает успешную сборку.

### Скачать и запустить полученный MCP

Скачайте архив по ссылке из ответа и сохраните как
`mcp/calculator-builder/out/ppd.zip` (каталог создайте при необходимости).
Сверьте размер и SHA-256 с ответом конструктора. Ссылка действует ограниченное
время; при истечении повторите сборку. Для нового экземпляра:

```powershell
$ErrorActionPreference = 'Stop'
Get-FileHash mcp/calculator-builder/out/ppd.zip -Algorithm SHA256
$packageDir = Join-Path 'mcp/calculator-builder/out' ('ppd-' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath mcp/calculator-builder/out/ppd.zip -DestinationPath $packageDir -ErrorAction Stop
docker build -t ppd-calculator:local $packageDir
if ($LASTEXITCODE -ne 0) { throw 'Calculator image build failed' }
docker run -d --name ppd-calculator --network calculator-builder-local_default --read-only --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges --pids-limit 128 --memory 2g --cpus 2 --tmpfs /tmp:rw,noexec,nosuid,size=64m -p 127.0.0.1:18089:8080 ppd-calculator:local
if ($LASTEXITCODE -ne 0) { throw 'Calculator startup failed' }
& ./mcp/calculator-builder/scripts/wait_ping.ps1 -Uri http://127.0.0.1:18089/ping
docker run --rm --network calculator-builder-local_default -v "${PWD}/mcp/calculator-builder/scripts:/checks:ro" --entrypoint python calculator-builder:local /checks/check_generated.py http://ppd-calculator:8080/mcp
if ($LASTEXITCODE -ne 0) { throw 'Calculator checks failed' }
```

Имя контейнера и порт должны быть свободны. Каждый запуск этих команд распаковывает
ZIP в новый каталог, чтобы файлы другого архива не попали в сборку. Проверочный скрипт
вызывает каждый метод с `example` и ожидает отказ на пустых входах; последнее
подходит приведённым демо с обязательными полями, но не всем возможным калькуляторам.
Подключите результат в AppFactory: `http://host.docker.internal:18089/mcp` для Docker
Desktop. Импортируйте обнаруженные методы и bundle `AppFactory-ppd.json`.

## Демо 2: инженер сравнивает режимы

Новый проект, workflow `ppd_energy_compare_demo`, режим `auto`.
Запрос из [ppd-compare-request.txt](examples/ppd-compare-request.txt):

> На КНС сейчас закачиваем 1200 м³ воды в сутки, хотим оценить вариант 1500 м³/сут.
> Перед насосом 0,5 МПа, после — 14 МПа в обоих вариантах. Суммарный КПД насосного
> агрегата 72%, работаем круглосуточно. Тариф 6,50 руб./кВт·ч, в месяце 30 суток.
> Сравни энергозатраты и стоимость: сколько дополнительно будем платить за сутки
> и месяц и сколько стоит закачать один кубометр? Покажи понятную таблицу
> для обсуждения с начальником цеха.

Ожидаемый результат при этих допущениях:

| Показатель | Текущий режим | Планируемый режим |
|---|---:|---:|
| Мощность, кВт | 260,417 | 325,521 |
| Электроэнергия, кВт·ч/сут | 6250 | 7812,5 |
| Стоимость, руб./сут | 40 625 | 50 781,25 |
| Стоимость, руб./30 суток | 1 218 750 | 1 523 437,50 |
| Стоимость кубометра, руб./м³ | 33,8542 | 33,8542 |

Разница — 10 156,25 руб./сут и 304 687,50 руб./месяц. Округление в тексте агента
может отличаться. В журнале должен быть вызов расчётного MCP с исходными данными,
а в ответе — допущения о постоянных давлении, КПД, тарифе и круглосуточной работе.
Для дополнительной ручной проверки задайте КПД 0 или давление после насоса ниже
давления до него: ожидается объяснение ошибки, без выдуманного результата.

## Демо 3: Дюпюи с синтетической моделью

Выполните команды разделов
[«Четыре примера и модель» и «Развёртывание результата»](../../handbook/how-to/calculator-builder.md#четыре-примера-и-модель).
Они обучают небольшой CPU-суррогат на синтетике, загружают файлы на локальный MinIO,
передают конструктору подписанные ссылки и разворачивают полученный `dupuit.zip`.
В ZIP входят веса `model.safetensors`, `config.json` и Python-код их загрузки.

Импортируйте `get_calculator_spec`, `calculate`, `predict` с развёрнутого endpoint
`http://host.docker.internal:18087/mcp` и примените `AppFactory-dupuit.json`.
Создайте проект с workflow `generated_calculator_demo` и запросом:

> Выполни учебный пример из спецификации созданного калькулятора Дюпюи.
> Вызови оба метода: calculate и predict. Покажи результаты в м3/с
> и объясни ограничение синтетической модели.

Оба метода дают примерно `0.00090958423589456` м³/с. В журнале нужны два реальных
расчётных вызова. Это проверка упаковки и инференса модели; совпадение с формулой
на учебном примере не является проверкой на промысловых данных.

## Если демо не проходит

- Нет инструментов у агента: сопоставьте фактические ID после Discover / Import
  с `allowed_mcp_tools` и системным промптом, проверьте выбранный tenant.
- Сборка прерывается по timeout: проверьте лимит соединения, потолок tenant,
  доступность runtime-образа и отчёт `stage` конструктора.
- ZIP недоступен: проверьте срок ссылки и `BUILDER_S3_PUBLIC_ENDPOINT`.
- Backend не видит MCP: проверьте endpoint из сети backend и разрешение локальных
  адресов. Не используйте `localhost` другого контейнера.
- Проект недоступен по ссылке: войдите пользователем tenant, в котором он создан.
  Для переноса демо создавайте новые проекты; ID и URL старого стенда не нужны.

Команды тестов сервиса находятся в [руководстве](../../handbook/how-to/calculator-builder.md#тесты-сервиса).
