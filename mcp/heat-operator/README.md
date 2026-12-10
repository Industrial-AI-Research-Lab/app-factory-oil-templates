# Учебный нейрооператор теплопроводности

`predict_temperature(profile, time_s)` принимает 17 температур в °C на равномерной
сетке и время от 0 до 300 с включительно. Стержень длиной 0,1 м имеет
температуропроводность 10⁻⁵ м²/с, оба конца поддерживаются при 0 °C. Начальный
профиль задаётся смесью первых двух синусоидальных мод.

При каждом старте MCP обучает на CPU сеть с двумя выходами. Для целых секунд от
0 до 300 целевые коэффициенты затухания равны `exp(-α (kπ/L)² t)`, где
`k = 1, 2`. Скрытый слой состоит из фиксированных ReLU с узлами через 5 с.
Выходные веса подбираются методом наименьших квадратов. При прогнозе начальный
профиль раскладывается по двум модам, и сеть предсказывает их затухание.

Контрольный профиль равен `100 sin(πi/16)` для `i = 0…16`. В момент 70,23 с
эталон равен половине начального профиля с точностью до округления времени.
Это время лежит между обучающими отсчётами. [Эталон и проверка](server/heat_operator/control.py)
отделены от [обучения](server/heat_operator/model.py).

## Какого агента создать

В тенанте нужен один агент AppFactory — **Инженер теплопроводности**. Он получает
начальные температуры и время из задания пользователя, вызывает MCP и сообщает
результат сверки. Роль пользователя в автоматическом прогоне выполняет
скрипт `heat_operator.engineer`. Оба раздела ниже описывают конфигурацию,
которую можно создать вручную или импортировать из [bundle.json](bundle.json).

| Поле агента | Значение |
| --- | --- |
| Идентификатор и системное имя | `heat_operator_engineer` |
| Отображаемое имя | Инженер теплопроводности |
| Тип / класс | `generic` / `GenericAgent` |
| Разрешённые фазы | `heat_prediction` |
| Разрешённые MCP-инструменты | Только `heat-operator.predict_temperature` из зарегистрированного сервера `heat-operator` |
| Встроенные инструменты и получатели делегирования | Оба списка пустые |
| Состояние и потоковый режим | `enabled = true`, `use_streaming = true` |

В поле **System prompt** вставьте текст из конфигурации агента:

```text
Use the JSON arguments from user_prompt to call your single predict_temperature tool exactly once. Copy all 17 profile values and time_s as supplied. Report the tool's temperatures_c and control verdict, including max_error_c or the failure reason, in the user's language. A missing or failed call means the check failed. Never estimate temperatures or infer a pass from the request.
```

## Как собрать workflow

Создайте статический workflow (`execution_mode = static`) с идентификатором и
системным именем `heat_operator_demo`, отображаемое имя — **Теплопроводность
стержня**. Соедините три узла двумя безусловными переходами:

| ID узла | Тип | Настройки |
| --- | --- | --- |
| `start` | `start` | Переход в `predict` |
| `predict` | `phase` | Метка «Прогноз температуры». Задайте `task_type` и `phase_label` равными `heat_prediction`. Выберите агента напрямую (`agent_selection = direct`, `agent_type = heat_operator_engineer`). Вход — `reads = ["user_prompt"]`, делегирование выключено (`can_delegate = false`). Переход в `end` |
| `end` | `end` | Завершение workflow |

Инструкция рабочей фазы (`description`):

```text
Pass the engineer's profile and time to the tool and return its measured result.
```

При запуске выберите именно `heat_operator_demo`. Для проверки откройте в журнале
проекта результат вызова инструмента и найдите в нём `temperatures_c` и `control`.

## Проверка на стенде

1. Из корня репозитория соберите локальный образ и ZIP для администратора
   тенанта. В PowerShell выполните

   ```powershell
   docker build -t AppFactory-heat-operator:local mcp/heat-operator/server
   Compress-Archive -Path mcp/heat-operator/server/* -DestinationPath "$env:TEMP/heat-operator.zip" -Force
   ```

2. В **MCP Tools → Import from ZIP** задайте Server ID `heat-operator` и загрузите
   архив. Выберите корневой Dockerfile и режим **STDIO (docker image)**, выполните
   **Build and test**, затем обнаружение и импорт `predict_temperature`.
   Запомните имя функции для LLM из карточки инструмента.
3. В том же тенанте создайте агента и workflow по разделам выше либо импортируйте
   оба объекта одним bundle. Для импорта проверьте [bundle.json](bundle.json) через
   `POST /api/admin/config-bundle/dry-run` и импортируйте через
   `POST /api/admin/config-bundle/apply`. Обе операции принимают JSON с полями
   `target_tenant_id` и `bundle`, куда передаётся содержимое файла.
4. Проверяющий запускает сценарий с действующим токеном пользователя этого тенанта
   в переменной окружения `AppFactory_ACCESS_TOKEN`. Команда создаёт один проект
   в prod, печатает его ID и ждёт завершения. При другом имени функции для LLM
   добавьте `--wire-name <имя из карточки>`.

   ```powershell
   docker run --rm -e AppFactory_ACCESS_TOKEN AppFactory-heat-operator:local python -m heat_operator.engineer --api-url https://AppFactory.example.com/api
   ```

5. Откройте созданный проект и раскройте вызов в журнале. В аргументах должны быть
   17 температур и `time_s = 70.23`. В результате `temperatures_c` содержит 17
   значений с нулями на концах и температурой около 50 °C в центре.
   Успешная сверка даёт `control.status = passed` и `control.max_error_c ≤ 1`.
   Сценарий повторяет сверку по паре записей вызова и результата. Сбой MCP,
   отсутствие пары, подмена аргументов, повреждённый профиль или превышение допуска
   завершают сценарий кодом 1 с причиной.

Для ручной подачи запроса выведите задание командой ниже, выберите workflow
`heat_operator_demo` и вставьте задание при создании проекта.

```powershell
docker run --rm AppFactory-heat-operator:local python -m heat_operator.engineer
```

Для других допустимых смесей инструмент также возвращает прогноз.
Поле `control` относится только к указанному контрольному опыту и при других
исходных данных содержит `control_input_mismatch`.

## Тесты примера

Из корня репозитория после сборки образа выполните

```powershell
$demo = (Resolve-Path mcp/heat-operator).Path
docker run --rm --network none --mount "type=bind,source=$demo,target=/demo,readonly" -w /demo -e PYTHONPATH=/demo/server AppFactory-heat-operator:local python -m unittest discover -s tests -v
```
