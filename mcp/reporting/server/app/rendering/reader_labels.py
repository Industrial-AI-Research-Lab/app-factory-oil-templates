LABELS = {
    "evidence_level": {
        "statement": "Заявление",
        "laboratory": "Лабораторные данные",
        "field": "Полевые испытания",
        "operational": "Промышленная эксплуатация",
        "not_established": "Не установлен",
    },
    "evidence_level_help": {
        "statement": "Сообщение или анонс без описания проверки",
        "laboratory": "Результат лабораторных испытаний",
        "field": "Результат опытных или полевых испытаний",
        "operational": "Применение в штатной эксплуатации",
        "not_established": "Источник не позволяет определить уровень",
    },
    "decision": {
        "include": "Включена",
        "exclude": "Исключена",
        "uncertain": "Не определено",
    },
    "company_role": {
        "developer": "разработчик",
        "adopter": "внедряет",
        "partner": "партнёр",
    },
    "adoption_stage": {
        "announced": "Объявлено",
        "pilot": "Пилотное внедрение",
        "deployed": "Внедрено",
    },
    "date_basis": {
        "extract": "дата со страницы",
        "search": "дата из метаданных поиска",
    },
    "topic": {"news": "новости", "general": "общий поиск"},
    "resolution": {"resolved": "Устранено", "unresolved": "Не устранено"},
    "assessment": {"accepted": "Дата принята", "rejected": "Дата отклонена"},
    "relevance": {
        "relevant": "по теме",
        "marginal": "косвенно по теме",
        "off_topic": "не по теме",
    },
    "failure_code": {
        "PROVIDER_FAILED": "ошибка провайдера извлечения",
        "PROVIDER_TIMEOUT": "истекло время ожидания провайдера",
        "PROVIDER_UNAVAILABLE": "провайдер извлечения недоступен",
        "PROVIDER_RESPONSE_INVALID": "некорректный ответ провайдера",
        "PROVIDER_RESPONSE_TOO_LARGE": "слишком большой ответ провайдера",
        "SOURCE_TOO_LARGE": "превышен лимит размера снимка",
    },
    "value_type": {
        "string": "текст",
        "integer": "целое число",
        "number": "число",
        "boolean": "да/нет",
        "string_list": "список строк",
    },
}
REFERENCE_COLUMN_LABELS = {"source_id": "Источник", "fragment_id": "Фрагмент"}
NEWS_COLUMN_LABELS = {
    "source_id": "Источник",
    "title": "Заголовок",
    "decision": "Решение",
    "reason": "Причина",
    "categories": "Категории",
    "selected_published_date": "Дата публикации",
    "event_id": "Событие",
    "description": "Описание",
    "technology": "Технология",
    "task": "Задача",
    "object": "Объект",
    "time": "Дата события",
    "evidence_level": "Уровень доказательности",
    "evidence": "Доказательства",
    "merge_reason": "Основание объединения",
    "limitations": "Ограничения",
    "id": "Замечание",
    "event_ids": "События",
    "issue": "Проблема",
    "action": "Действие",
    "resolution": "Статус",
    "resolution_reason": "Обоснование",
    "text": "Запрос",
    "language": "Язык",
    "subtopic": "Подтема",
    "domain_group": "Группа сайтов",
    "rows": "Найдено строк",
    "failed": "Отказ",
    "saved": "Сохранено",
    "included": "Включено",
    "summary": "Краткое содержание",
    "keywords": "Ключевые слова",
    "relevance": "Релевантность",
    "group": "Группа сайтов",
    "label": "Название группы",
    "round": "Раунд",
    "request_id": "Запрос discovery",
    "raw_rows": "Строк выдачи",
    "unique_rows": "Уникальных",
    "dropped_out_of_window": "Вне окна",
    "returned": "Возвращено",
}
CODED_COLUMNS = {
    "decision": "decision",
    "evidence_level": "evidence_level",
    "resolution": "resolution",
    "relevance": "relevance",
}
MISSING_TEXT = "не указано"
MISSING_REFS_TEXT = (
    "часть строк не ссылается на источник и фрагмент; адресная ссылка недоступна."
)
SHORT_SHA_CHARS = 12


def readable_rows(rows, keys):
    return [{key: cell_text(key, row[key]) for key in keys} for row in rows]


def cell_text(key, value):
    if key in CODED_COLUMNS and isinstance(value, str):
        return LABELS[CODED_COLUMNS[key]].get(value, value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return "; ".join(value)
    if isinstance(value, list) and all(
        isinstance(item, dict) and isinstance(item.get("quote"), str) for item in value
    ):
        return "\n".join(f"«{item['quote']}»" for item in value)
    return value


def brief_text(brief):
    def listed(values, empty):
        return ", ".join(map(str, values)) if values else empty

    start, end, topic = (
        brief.get("start_date"),
        brief.get("end_date"),
        brief.get("topic"),
    )
    return "; ".join(
        (
            f"Запрос: {brief.get('query') or MISSING_TEXT}",
            f"режим поиска: {LABELS['topic'].get(topic, topic or MISSING_TEXT)}",
            f"период: {start or 'без начала'} — {end or 'без окончания'}",
            f"включённые домены: {listed(brief.get('include_domains'), 'не ограничены')}",
            f"исключённые домены: {listed(brief.get('exclude_domains'), 'нет')}",
            f"форматы: {listed(brief.get('formats'), MISSING_TEXT)}",
        )
    )


def short_sha(value):
    return value[:SHORT_SHA_CHARS] + "…" if len(value) > SHORT_SHA_CHARS else value
