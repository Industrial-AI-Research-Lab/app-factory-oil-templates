import hashlib
from datetime import date, timedelta


def news_document(event_count=1, sources_per_event=2, **event_changes):
    publications, events = [], []
    for index in range(event_count):
        source_ids = []
        for offset in range(sources_per_event):
            number = index * sources_per_event + offset
            source_id = f"{number:064x}"
            source_ids.append(source_id)
            publications.append(
                {
                    "source_id": source_id,
                    "title": f"Публикация {number}: испытание полимерного заводнения",
                    "url": f"https://news{number}.example.ru/article",
                    "decision": "include",
                    "reason": "Сообщает о результате испытания.",
                    "categories": ["полимерное заводнение"],
                    "evidence": [{"quote": "Коэффициент извлечения вырос."}],
                    "limitations": [],
                    "event_ids": [f"event-{index}"],
                    "published_date": "2026-09-10",
                    "search_published_date": None,
                    "selected_published_date": "2026-09-10",
                    "date_basis": "extract",
                    "date_limitation": None,
                }
            )
        events.append(
            {
                "event_id": f"event-{index}",
                "description": f"Событие {index}: опытно-промышленное испытание",
                "technology": f"Технология {index % 3}",
                "task": "Повышение нефтеотдачи",
                "object": None,
                "time": None,
                "evidence_level": "field",
                "categories": ["полимерное заводнение"],
                "limitations": [],
                "source_ids": source_ids,
                "evidence": [
                    {"source_id": s, "quote": "Коэффициент извлечения вырос."}
                    for s in source_ids
                ],
                "merge_reason": "Одно и то же испытание.",
                **event_changes,
            }
        )
    return {
        "schema_version": 1,
        "kind": "news-result",
        "brief": {
            "query": "полимерное заводнение",
            "topic": "news",
            "start_date": "2026-09-01",
            "end_date": "2026-09-30",
            "include_domains": [],
            "exclude_domains": [],
            "formats": ["json", "html", "csv", "pdf"],
        },
        "source_bundle": {"sha256": "b" * 64, "receipt": "r", "failures": []},
        "publications": publications,
        "events": events,
        "critique": {
            "correction_cycle": 0,
            "notes": [],
            "reviewed_events": [],
            "date_assessments": [],
        },
        "limitations": [],
        "statistics": {
            "publication_count": len(publications),
            "event_count": len(events),
            "categories": {},
        },
    }


LEVELS = ("statement", "laboratory", "field", "operational", "not_established")
CATEGORIES = (
    "production-modeling",
    "asset-reliability",
    "process-automation",
    "data-integration",
    "energy-management",
    "refining-processes",
)
DOMAINS = ("neftegaz.ru", "nprom.online", "tadviser.ru", "ogj.com", "rosneft.ru")
COMPANIES = ("Роснефть", "Газпром нефть", "Цифра", "Татнефть", "Schlumberger")
STAGES = ("announced", "pilot", "deployed", None)


def broad_news_document(publications=60, events=30, included=None):
    included = publications - publications // 4 if included is None else included
    sources = []
    for index in range(publications):
        url = f"https://{DOMAINS[index % len(DOMAINS)]}/news/{index}"
        source_id = hashlib.sha256(url.encode()).hexdigest()
        decision = (
            "include"
            if index < included
            else ("uncertain" if index % 5 == 0 else "exclude")
        )
        published = (date(2026, 6, 1) + timedelta(days=index * 2)).isoformat()
        sources.append(
            {
                "source_id": source_id,
                "decision": decision,
                "reason": f"Причина решения {index}",
                "categories": [CATEGORIES[index % len(CATEGORIES)]],
                "evidence": (
                    [{"quote": f"Цитата номер {index}"}]
                    if decision != "exclude"
                    else []
                ),
                "limitations": [],
                "title": f"Публикация {index}",
                "url": url,
                "published_date": published,
                "search_published_date": None,
                "selected_published_date": published,
                "date_basis": "extract",
                "date_limitation": None,
                "event_ids": [],
            }
        )
    included_ids = [s["source_id"] for s in sources if s["decision"] == "include"]
    event_rows = []
    for index in range(events):
        source_id = included_ids[index % len(included_ids)]
        stage = STAGES[index % len(STAGES)]
        month = f"2026-{(index % 6) + 4:02d}"
        event_rows.append(
            {
                "event_id": f"event-{index + 1}",
                "description": f"Событие {index + 1}",
                "technology": f"Технология {index % 7}",
                "task": "Оптимизация добычи",
                "object": None,
                "time": "сентябрь 2026" if index == 0 else month,
                "evidence_level": LEVELS[index % len(LEVELS)],
                "categories": [CATEGORIES[index % len(CATEGORIES)]],
                "limitations": [],
                "source_ids": [source_id],
                "evidence": [
                    {
                        "source_id": source_id,
                        "quote": f"Цитата номер {sources.index(next(s for s in sources if s['source_id'] == source_id))}",
                    }
                ],
                "merge_reason": "Единственный источник",
                "companies": [
                    {
                        "name": COMPANIES[index % len(COMPANIES)],
                        "role": ("developer", "adopter", "partner")[index % 3],
                        "source_id": source_id,
                        "quote": "Цитата",
                    }
                ],
                "adoption": (
                    None
                    if stage is None
                    else {"stage": stage, "source_id": source_id, "quote": "Цитата"}
                ),
            }
        )
    for event in event_rows:
        for source in sources:
            if source["source_id"] in event["source_ids"]:
                source["event_ids"].append(event["event_id"])
    queries = [
        {
            "id": f"q{n:02d}",
            "text": f"формулировка {n}",
            "language": "ru" if n % 2 else "en",
            "topic": "news",
            "search_depth": "advanced",
            "subtopic": CATEGORIES[n % 6],
            "domain_group": "ru-industry-media" if n % 3 == 0 else None,
            "include_domains": ["neftegaz.ru", "nprom.online"] if n % 3 == 0 else [],
        }
        for n in range(1, 13)
    ]
    categories = {}
    for source in sources:
        if source["decision"] == "include":
            for category in source["categories"]:
                categories.setdefault(
                    category, {"publication_count": 0, "event_count": 0}
                )["publication_count"] += 1
    for event in event_rows:
        for category in event["categories"]:
            categories.setdefault(category, {"publication_count": 0, "event_count": 0})[
                "event_count"
            ] += 1
    decisions = {}
    for source in sources:
        decisions[source["decision"]] = decisions.get(source["decision"], 0) + 1
    evidence_levels = {}
    for event in event_rows:
        evidence_levels[event["evidence_level"]] = (
            evidence_levels.get(event["evidence_level"], 0) + 1
        )
    return {
        "schema_version": 2,
        "kind": "news-result",
        "brief": {
            "query": "формулировка 1",
            "topic": "news",
            "start_date": "2026-04-01",
            "end_date": "2026-09-30",
            "include_domains": [],
            "exclude_domains": [],
            "formats": ["json", "html", "csv", "pdf"],
            "query_plan": {"catalog_version": "1.0.0", "queries": queries},
        },
        "source_bundle": {
            "sha256": "b" * 64,
            "receipt": "v1." + "r" * 43,
            "failures": [{"url": "https://ogj.com/lost", "code": "PROVIDER_FAILED"}],
        },
        "publications": sources,
        "events": event_rows,
        "critique": {
            "correction_cycle": 0,
            "notes": [],
            "date_assessments": [],
            "reviewed_events": [],
        },
        "limitations": [],
        "statistics": {
            "publication_count": len(included_ids),
            "event_count": events,
            "decisions": decisions,
            "categories": dict(sorted(categories.items())),
            "evidence_levels": evidence_levels,
        },
        "discovery": {
            "plan_sha256": "c" * 64,
            "request_id": "disc-1",
            "catalog_version": "1.0.0",
            "query_count": 12,
            "raw_rows": 240,
            "candidates": 96,
            "saved": publications,
            "extraction_failed": 1,
            "included": len(included_ids),
            "events": events,
            "per_query": [
                {
                    "id": q["id"],
                    "text": q["text"],
                    "language": q["language"],
                    "subtopic": q["subtopic"],
                    "domain_group": q["domain_group"],
                    "rows": 20,
                    "failed": "PROVIDER_UNAVAILABLE" if q["id"] == "q12" else None,
                    "saved": 10,
                    "included": 7,
                }
                for q in queries
            ],
            "per_domain_group": [
                {"group": "ru-industry-media", "saved": 24, "included": 18}
            ],
        },
    }
