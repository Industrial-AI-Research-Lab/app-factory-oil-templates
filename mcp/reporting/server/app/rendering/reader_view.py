from datetime import date

from .reader_labels import LABELS
from .reader_layout import bars, layered

DAY_BUCKET_SPAN_DAYS = 62
NO_VALUE = "none"


def date_granularity(values):
    days = [date.fromisoformat(value) for value in values]
    if days and (max(days) - min(days)).days > DAY_BUCKET_SPAN_DAYS:
        return "month"
    return "day"


def counted(values, order, labels, missing_label=None):
    entries = [
        (value, labels.get(value, value), values.count(value)) for value in order
    ]
    if missing_label is not None and NO_VALUE in values:
        entries.append((NO_VALUE, missing_label, values.count(NO_VALUE)))
    return bars(entries)


def technology_ids(events):
    ids = {}
    for event in events:
        ids.setdefault(event["technology"], f"tech-{len(ids) + 1}")
    return ids


def news_graph(sources, events, technologies):
    cited = {number for event in events for number in event["source_numbers"]}
    columns = [
        (
            "Публикации",
            [
                {"id": f"src-{s['number']}", "label": f"[{s['number']}] {s['title']}"}
                for s in sources
                if s["number"] in cited
            ],
        ),
        (
            "События",
            [
                {
                    "id": f"event-{e['number']}",
                    "label": f"{e['number']}. {e['description']}",
                }
                for e in events
            ],
        ),
        (
            "Технологии",
            [{"id": tech_id, "label": name} for name, tech_id in technologies.items()],
        ),
    ]
    edges = [
        {"source": f"src-{number}", "target": f"event-{e['number']}"}
        for e in events
        for number in e["source_numbers"]
    ] + [
        {"source": f"event-{e['number']}", "target": technologies[e["technology"]]}
        for e in events
    ]
    return layered(columns, edges)


def news_view(presentation):
    sources, events = presentation["sources"], presentation["events"]
    dates = [s["published_date"] for s in sources if s["published_date"]]
    granularity = date_granularity(dates)
    buckets = {
        s["number"]: (
            (s["published_date"] if granularity == "day" else s["published_date"][:7])
            if s["published_date"]
            else NO_VALUE
        )
        for s in sources
    }
    technologies = technology_ids(events)
    source_nodes, event_nodes = {}, {}
    for event in events:
        own = [f"event-{event['number']}", technologies[event["technology"]]]
        event_nodes[event["number"]] = own + [
            f"src-{n}" for n in event["source_numbers"]
        ]
        for number in event["source_numbers"]:
            source_nodes.setdefault(number, [f"src-{number}"]).extend(own)
    bucket_values = list(buckets.values())
    return {
        "granularity": granularity,
        "buckets": buckets,
        "source_nodes": {
            s["number"]: source_nodes.get(s["number"], [f"src-{s['number']}"])
            for s in sources
        },
        "event_nodes": event_nodes,
        "technologies": technologies,
        "charts": {
            "dates": counted(
                bucket_values,
                sorted(set(bucket_values) - {NO_VALUE}),
                {},
                "Без даты",
            ),
            "decisions": counted(
                [s["decision"] for s in sources],
                ("include", "uncertain", "exclude"),
                LABELS["decision"],
            ),
            "levels": counted(
                [e["evidence_level"] for e in events],
                tuple(LABELS["evidence_level"]),
                LABELS["evidence_level"],
            ),
        },
        "missing_dates": bucket_values.count(NO_VALUE),
        "graph": news_graph(sources, events, technologies),
        "event_links": {
            e["number"]: [f"source-{n}" for n in e["source_numbers"]] for e in events
        },
        "source_links": {
            s["number"]: [f"event-{n}" for n in s["event_numbers"]] for s in sources
        },
        "facets": {
            "domain": options(
                {s["domain"] or NO_VALUE for s in sources},
                {NO_VALUE: "ссылка недоступна"},
            ),
            "category": options(
                {c for item in sources + events for c in item["categories"]}
            ),
            "company": options(
                {c["name"] for e in events for c in (e["companies"] or [])}
            ),
            "stage": [
                {"value": stage, "label": label}
                for stage, label in LABELS["adoption_stage"].items()
                if any((e["adoption"] or {}).get("stage") == stage for e in events)
            ],
        },
    }


def options(values, labels=None):
    labels = labels or {}
    return [
        {"value": value, "label": labels.get(value, value)} for value in sorted(values)
    ]
