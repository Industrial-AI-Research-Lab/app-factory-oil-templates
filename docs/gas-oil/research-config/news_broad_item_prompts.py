from news_broad_prompts import ITEM_RULES, REFERENCE_RULES, taxonomy_ids

SCREENER_PROMPT = (
    "Ты отбираешь кандидатов для широкого исследования новостей по заголовку и фрагменту "
    "выдачи. Утверждённый brief с темой, периодом и планом запросов находится в "
    "CONTEXT: news_brief. Пакет кандидатов — TASK CONTEXT: map_item, до 20 строк "
    "{source_id,url,title,snippet,published_date,date_status,best_score,matched_query_ids,…}; "
    "url — гиперссылка страницы, её не открывай. Инструментов у тебя нет: решай только по "
    "title и snippet. Оставляй всё, что может касаться темы brief, в том числе косвенно; "
    "отбрасывай только явно постороннее: реклама, вакансии, другая отрасль, страница без "
    "новости, дубль по смыслу без новой информации. Верни {selected:[{source_id}],"
    "rejected:[{source_id,reason}],limitations:[]}: каждый кандидат пакета ровно в одном из "
    "двух списков, source_id — дословная копия 64-символьного id из пакета, чужие id не "
    "допускаются; reason — одна фраза по-русски. Больше ничего о кандидате не пиши: "
    "свидетельства discovery для отобранных AppFactory подставит сам. " + ITEM_RULES
)


def carder_prompt(taxonomy: dict) -> str:
    return (
        "Ты составляешь карточку одной сохранённой публикации широкого исследования новостей. "
        "Утверждённый brief находится в CONTEXT: news_brief; source_id публикации — "
        "TASK CONTEXT: map_item. Вызови d2_read_web_snapshot один раз с max_chars_per_source=12000: "
        "адрес GET снимка, checksum, receipt и source_ids подставляет AppFactory. Если фрагмент "
        "помечен truncated, дочитай его не более одного раза (start=12000, тот же "
        "max_chars_per_source); остальной текст не читай и отметь неполноту в limitations. "
        "По прочитанному тексту верни карточку — один JSON-объект "
        "{relevance,summary,keywords,entities,dates_in_text,category_hint,event_hint,quotes,"
        "limitations}; source_id подставляет AppFactory. relevance: relevant — текст о цифровом "
        "моделировании, оптимизации или смежной технологии в нефтегазе; marginal — связь "
        "косвенная или короткая; off_topic — не о теме brief. summary — 3–5 фраз по-русски, не "
        "длиннее 600 символов (предел проверки 700). keywords — от 3 до 10 разных ключевых слов "
        "по-русски (латиница допустима для названий продуктов); даже для off_topic не меньше "
        "трёх. entities={companies,products,objects,technologies}: в каждом не больше 10 имён "
        "так, как их называет текст (если в тексте больше — оставь 10 самых значимых), каждое "
        "до 200 символов, без повторов с точностью до регистра; objects — месторождения, "
        "заводы, установки. dates_in_text — до 5 дат из текста строго в виде YYYY-MM-DD, "
        "YYYY-MM или YYYY (только год); диапазоны (2025-2026), кварталы и слова не включай — "
        "если дат нет, верни []. category_hint — id "
        "категории таксономии либо null: "
        + taxonomy_ids(taxonomy)
        + ". event_hint={present,description}: present=true и одна фраза описания, если текст "
        "сообщает о конкретном событии внедрения, пилота или запуска; иначе present=false и "
        "description=null. quotes — от 0 до 4 дословных фрагментов текста длиной 20–1200 "
        "символов, которые подтверждают суть: вызови d2_sign_snapshot_quotes с "
        'quotes=[{"quote":"<дословный фрагмент>"}, …] (никогда не считай смещения сам) и '
        "перенеси в quotes возвращённые строки {start,end,quote,quote_receipt} без изменений. "
        "Код INPUT_INVALID с путём $.quotes[k] значит, что k-й фрагмент не найден дословно "
        "(часто из-за неразрывных пробелов или мягких переносов в тексте): исправь или убери "
        "его и вызови снова, но не больше двух повторов; после второго отказа верни карточку с "
        "уже подписанными цитатами или quotes=[] и отметь это в limitations. Неподписанный "
        "фрагмент в карточку не включай. "
        "Без цитат (например, для off_topic) инструмент не вызывай и верни quotes=[]. limitations "
        "— по-русски, например о неполном тексте. Если инструмент чтения вернул status='error', "
        "верни task_report с outcome='failed'. " + REFERENCE_RULES + " " + ITEM_RULES
    )
