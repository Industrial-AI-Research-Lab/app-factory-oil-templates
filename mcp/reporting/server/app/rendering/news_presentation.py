from urllib.parse import urlsplit

QUOTE_PREVIEW_CHARS = 280


def safe_url(value):
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return value


def quote_view(quote):
    if len(quote) <= QUOTE_PREVIEW_CHARS:
        return {"quote": quote, "preview": quote, "truncated": False}
    cut = quote[:QUOTE_PREVIEW_CHARS]
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    preview = (cut[:boundary] if boundary > 0 else cut).rstrip()
    return {"quote": quote, "preview": preview, "truncated": True}


def source_order(document):
    cited = []
    for event in document["events"]:
        for source_id in event["source_ids"]:
            if source_id not in cited:
                cited.append(source_id)
    known = {item["source_id"] for item in document["publications"]}
    order = [source_id for source_id in cited if source_id in known]
    order += [
        item["source_id"]
        for item in document["publications"]
        if item["source_id"] not in order
    ]
    return {source_id: index + 1 for index, source_id in enumerate(order)}


def attributed(value, numbers):
    return {
        **{key: item for key, item in value.items() if key != "source_id"},
        "source_number": numbers.get(value["source_id"]),
    }


def event_view(event, index, numbers):
    companies = event.get("companies")
    adoption = event.get("adoption")
    return {
        "number": index + 1,
        "event_id": event["event_id"],
        "description": event["description"],
        "technology": event["technology"],
        "task": event["task"],
        "object": event["object"],
        "time": event["time"],
        "evidence_level": event["evidence_level"],
        "categories": list(event["categories"]),
        "companies": (
            None
            if companies is None
            else [attributed(item, numbers) for item in companies]
        ),
        "adoption": None if adoption is None else attributed(adoption, numbers),
        "evidence": [
            {
                "source_number": numbers.get(item["source_id"]),
                **quote_view(item["quote"]),
            }
            for item in event["evidence"]
        ],
        "source_numbers": sorted(
            numbers[s] for s in event["source_ids"] if s in numbers
        ),
        "merge_reason": event["merge_reason"],
        "limitations": list(event["limitations"]),
    }


def source_view(publication, numbers, event_numbers):
    url = safe_url(publication["url"])
    return {
        "number": numbers[publication["source_id"]],
        "source_id": publication["source_id"],
        "title": publication["title"],
        "url": url,
        "domain": urlsplit(url).hostname if url else None,
        "decision": publication["decision"],
        "reason": publication["reason"],
        "categories": list(publication["categories"]),
        "published_date": publication.get("selected_published_date"),
        "date_basis": publication.get("date_basis"),
        "date_limitation": publication.get("date_limitation"),
        "extract_date": publication.get("published_date"),
        "search_date": publication.get("search_published_date"),
        "evidence": [quote_view(item["quote"]) for item in publication["evidence"]],
        "limitations": list(publication["limitations"]),
        "event_numbers": sorted(
            event_numbers[e] for e in publication["event_ids"] if e in event_numbers
        ),
    }


def review_view(critique, numbers, event_numbers):
    return {
        "correction_cycle": critique["correction_cycle"],
        "notes": [
            {
                "id": note["id"],
                "issue": note["issue"],
                "action": note["action"],
                "resolution": note["resolution"],
                "resolution_reason": note["resolution_reason"],
                "source_numbers": sorted(
                    numbers[s] for s in note["source_ids"] if s in numbers
                ),
                "events": [
                    {"event_id": event_id, "number": event_numbers.get(event_id)}
                    for event_id in note["event_ids"]
                ],
            }
            for note in critique["notes"]
        ],
        "date_assessments": [
            {
                "source_number": numbers.get(item["source_id"]),
                "assessment": item["assessment"],
                "reason": item["reason"],
            }
            for item in critique["date_assessments"]
        ],
    }


def news_presentation(document):
    numbers = source_order(document)
    event_numbers = {
        event["event_id"]: index + 1 for index, event in enumerate(document["events"])
    }
    sources = sorted(
        (source_view(p, numbers, event_numbers) for p in document["publications"]),
        key=lambda source: source["number"],
    )
    brief = document["brief"]
    critique = document["critique"]
    decisions = [source["decision"] for source in sources]
    limitations = list(document["limitations"]) + [
        f"Не удалось извлечь источник: {failure['url']} ({failure['code']})"
        for failure in document["source_bundle"]["failures"]
    ]
    result = {
        "kind": "news",
        "question": brief["query"],
        "topic": brief["topic"],
        "period": {"start": brief["start_date"], "end": brief["end_date"]},
        "domains": {
            "include": list(brief["include_domains"]),
            "exclude": list(brief["exclude_domains"]),
        },
        "formats": list(brief["formats"]),
        "counts": {
            "publications": len(sources),
            **{
                name: decisions.count(name)
                for name in ("include", "exclude", "uncertain")
            },
            "events": len(document["events"]),
            "unresolved_notes": sum(
                note["resolution"] == "unresolved" for note in critique["notes"]
            ),
        },
        "events": [
            event_view(event, index, numbers)
            for index, event in enumerate(document["events"])
        ],
        "sources": sources,
        "review": review_view(critique, numbers, event_numbers),
        "limitations": limitations,
        "provenance": {
            "schema_version": document["schema_version"],
            "source_bundle_sha256": document["source_bundle"]["sha256"],
        },
    }
    if "discovery" in document:
        result["discovery"] = discovery_view(document["discovery"])
        result["query_plan"] = document["brief"].get("query_plan")
    return result


def discovery_view(discovery):
    funnel = [
        ("Кандидаты", discovery["candidates"]),
        ("Сохранено в snapshot", discovery["saved"]),
        ("Включено", discovery["included"]),
        ("События", discovery["events"]),
    ]
    top = max((count for _, count in funnel), default=0)
    return {
        **discovery,
        "funnel": [
            {
                "label": label,
                "count": count,
                "percent": round(100 * count / top) if top else 0,
            }
            for label, count in funnel
        ],
        "failed_queries": [row for row in discovery["per_query"] if row.get("failed")],
    }
