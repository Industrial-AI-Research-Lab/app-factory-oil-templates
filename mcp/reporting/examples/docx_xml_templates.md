# DOCX- и XML-шаблоны

Используются те же MCP-инструменты `prepare_report_template`,
`build_report_template`, `render_templated_report`; новых инструментов нет.
Все URL ниже — полные свежие presigned GET/PUT, полученные через инструменты
вложений AppFactory. Обозначения `<...>` заменяются результатами этих инструментов.
Хеши вычисляются по точным байтам файлов, включая бинарный ZIP для DOCX.

## DOCX: сохранить оформление бланка

Передайте исходный Word-файл напрямую в prepare с `source_format="docx"`.
Docling для этого пути не нужен. Preview содержит текст, таблицы и стабильные
ID, а оформление остаётся в исходном DOCX. После выбора полей и строк:

```json
{
  "source_url": "<GET исходного DOCX>",
  "source_sha256": "<SHA-256 исходного DOCX>",
  "source_format": "docx",
  "template_name": "corporate",
  "fields": [{
    "element_id": "<ID из prepare>", "original_value": "001",
    "field_name": "number", "field_type": "string", "label": "Номер отчёта"
  }],
  "tables": [],
  "template_upload_url": "<PUT corporate.html.j2>",
  "schema_upload_url": "<PUT corporate.schema.json>",
  "docx_template_upload_url": "<PUT corporate.docx.j2>"
}
```

Выделите три разных назначения. MIME для `.docx.j2` и `.docx`:
`application/vnd.openxmlformats-officedocument.wordprocessingml.document`.
Для HTML-шаблона — `text/plain`, для схемы — `application/json`.
Одна схема и одинаковые имена переменных используются обоими шаблонами.
В ответе `template_sha256` относится к HTML, `docx_template_sha256` — к DOCX.

Для заполнения Word передайте в `render_templated_report`:

```json
{
  "template_url": "<GET corporate.docx.j2>",
  "template_sha256": "<docx_template_sha256 из build>",
  "data": {"number": "2026-42"},
  "outputs": [{
    "format": "docx", "filename": "filled_report.docx",
    "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "upload_url": "<PUT filled_report.docx>"
  }],
  "manifest_upload_url": "<PUT export-manifest.json>"
}
```

Динамические таблицы описываются теми же `tables`, `row_ids` и строковыми
индексами `columns`, что для HTML. В DOCX используются служебные строки
`{%tr for row in works %}` / `{%tr endfor %}`; в готовом документе их нет.
Переданный массив задаёт число строк, включая ноль. Стили, колонтитулы,
нумерация и статические изображения сохраняются; ZIP и редактируемый Word XML
меняются, поэтому результат не равен исходному файлу побайтово.

Вложенные таблицы, объединённые ячейки динамических строк, замены в сложных
полях Word и многоабзацных динамических ячейках отклоняются явно. Внешние
relationships запрещены. RichText (`{{ r ... }}`), динамические изображения
и управляющие теги абзацев/ячеек не поддерживаются. Разорванные между runs
текстовые теги объединяются перед рендером; некорректный тег возвращается
в `TEMPLATE_INVALID`. Отсутствующее значение — `TEMPLATE_VARIABLE_MISSING`.

## XML: та же схема данных

Для готовой `.schema.json` вызовите build:

```json
{
  "source_url": "<GET corporate.schema.json>",
  "source_sha256": "<SHA-256 самого файла схемы>",
  "source_format": "schema_json", "target": "xml",
  "template_name": "corporate", "fields": [], "tables": [],
  "template_upload_url": "<PUT corporate.xml.j2>",
  "schema_upload_url": "<PUT corporate_xml.schema.json>"
}
```

`schema_json` используется только для build с `target="xml"`; prepare не нужен.
Build сохраняет XML-шаблон и копию схемы, без дополнительного HTML.
Без XSD корень — `report` (можно задать `xml_root`), скаляры становятся
элементами с именами переменных, таблица `works` — `<works><row>...</row></works>`.

При наличии XSD передайте его GET URL в `xsd_url`. Структуру определяет XSD.
Совпадающие имена сопоставляются автоматически; другие имена требуют явного
`xml_mapping`, например:

```json
{
  "xsd_url": "<GET exchange.xsd>",
  "xml_root": "Report",
  "xml_mapping": {
    "number": "/Report/@number",
    "works": "/Report/Work",
    "works.name": "/Report/Work/Description",
    "works.amount": "/Report/Work/Price"
  }
}
```

Пути абсолютные, по локальным именам элементов; атрибуты обозначаются `@`.
Поддерживаются self-contained XSD с `sequence`, вложенными элементами,
именованными/inline complex types, простыми атрибутами и повторяющимися
complex elements для массивов. При нескольких корневых элементах нужен
`xml_root`. `choice`, импорты/include, внешние схемы, повторяющиеся группы
и вложенные массивы требуют отдельного расширения и отклоняются явно.

Для рендера используйте GET `.xml.j2`, его `template_sha256`, обычный `data`,
один output с `format="xml"`, `filename="filled_report.xml"`,
`content_type="application/xml"`, отдельные PUT результата и manifest.
Передайте `xsd_url` также при рендере: сервис не хранит XSD между вызовами.
Валидность примеров из схемы по бизнес-ограничениям XSD при build не требуется;
реальные данные проверяются при render до любых PUT.

XML автоматически экранируется, затем разбирается безопасным lxml-парсером.
DTD, сущности и processing instructions запрещены. Невалидный XML даёт
`XML_INVALID`, нарушение XSD — `XML_SCHEMA_INVALID` с путём элемента.

## Инструкции вызывающему агенту

Используйте workflow и подключения из основного README. Дополните системный
промпт агента следующими правилами; формат инструмента берите из MCP discovery:

```text
DOCX-бланк передавай напрямую в prepare/build с source_format=docx, без Docling.
Получай SHA-256 исходных байтов. Выделяй три PUT: HTML-шаблон, DOCX-шаблон
и общую схему; DOCX PUT передавай как docx_template_upload_url.
Для PDF сохраняется путь через Docling JSON; DOCX-шаблон из PDF/HTML не создавай.
Для XML из готовой схемы используй build с source_format=schema_json,
target=xml, fields=[], tables=[] и отдельными PUT шаблона/копии схемы.
Если есть XSD, передавай xsd_url; смысловые несовпадения имён задавай
через xml_mapping. Не угадывай неизвестные обязательные элементы XSD.
Для заполнения выбирай шаблон по требуемому формату: .html.j2 для HTML/PDF,
.docx.j2 для DOCX, .xml.j2 для XML. Вычисляй хеш выбранного файла, а не исходника.
DOCX и XML рендери отдельными вызовами, каждый с одним output и manifest.
При XML передавай XSD заново. Не объявляй успех, если формат не ready.
```

Для второго проекта скачайте нужный шаблон и соответствующую схему из первого
и прикрепите их вместе с MD/JSON фактических данных; для XML приложите также XSD.
Для tenant reuse администратор загружает эти же файлы в Shared files.
PUT результатов сам по себе не регистрирует общие файлы тенанта.

## Проверки

Из корня репозитория в PowerShell:

```powershell
docker build --target test -f deploy/oil-mcp/reporting.Dockerfile -t reporting-test .
docker run --rm --mount "type=bind,source=$PWD,target=/workspace,readonly" reporting-test python -m pytest mcp/reporting/server/tests/test_docx_templates.py mcp/reporting/server/tests/test_xml_templates.py mcp/reporting/server/tests/test_docx_xml_tools.py mcp/reporting/server/tests/test_docx_xml_capacity.py mcp/reporting/server/tests/test_docx_xml_models.py -q
docker run --rm --mount "type=bind,source=$PWD,target=/workspace,readonly" reporting-test
```

Backend upload-validation тестам нужны зависимости backend: пакет `storage`
импортирует MongoDB-модули даже для проверки файлов. Используйте отдельный образ,
не добавляя эти зависимости в переносимый Reporting:

```powershell
docker build -f deploy/AppFactory/backend.Dockerfile -t AppFactory-template-upload-tests .
docker run --rm --entrypoint python AppFactory-template-upload-tests -m pytest --noconftest /app/src/tests/test_jinja_upload_validation.py /app/src/tests/test_docx_template_upload_validation.py -q
```

Приёмка на dev с корпоративным бланком: сравнить оформление в Word, проверить
заполненные поля, число строк и отсутствие тегов. XML дополнительно проверить
`xmllint --noout --schema exchange.xsd filled_report.xml`.
