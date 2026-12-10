import re
from collections import Counter

from .news_card_view import card_view_parts
from .reader_labels import LABELS
from .reader_view import NO_VALUE, news_view

STRENGTH = ("operational", "field", "laboratory", "statement", "not_established")
MAX_COMPANIES = 15
_MONTH = re.compile(r"(\d{4}-\d{2})(-\d{2})?")


def month_bucket(value):
    match = _MONTH.fullmatch(value) if isinstance(value, str) else None
    return match.group(1) if match else None


def event_matrix(events):
    categories = sorted({c for e in events for c in e["categories"]})
    return {
        "levels": list(STRENGTH),
        "rows": [
            {
                "category": category,
                "cells": [
                    {
                        "level": level,
                        "count": sum(
                            1
                            for e in events
                            if category in e["categories"]
                            and e["evidence_level"] == level
                        ),
                    }
                    for level in STRENGTH
                ],
            }
            for category in categories
        ],
    }


def stage_matrix(events, technologies):
    stages = [*LABELS["adoption_stage"], "none"]
    return {
        "stages": stages,
        "rows": [
            {
                "technology": name,
                "tech_id": tech_id,
                "cells": [
                    {
                        "stage": stage,
                        "count": sum(
                            1
                            for e in events
                            if e["technology"] == name
                            and ((e["adoption"] or {}).get("stage") or "none") == stage
                        ),
                    }
                    for stage in stages
                ],
            }
            for name, tech_id in technologies.items()
        ],
    }


def timeline(events):
    months, undated, event_months = {}, [], {}
    for event in events:
        bucket = month_bucket(event["time"])
        if bucket is None:
            undated.append(event["number"])
            event_months[event["number"]] = NO_VALUE
        else:
            months.setdefault(bucket, []).append(
                {"number": event["number"], "level": event["evidence_level"]}
            )
            event_months[event["number"]] = bucket
    return (
        [{"month": m, "events": months[m]} for m in sorted(months)],
        undated,
        event_months,
    )


def company_ranking(events):
    rows = {}
    for event in events:
        for company in event["companies"] or []:
            row = rows.setdefault(
                company["name"],
                {
                    "name": company["name"],
                    "developer": 0,
                    "adopter": 0,
                    "partner": 0,
                    "total": 0,
                },
            )
            row[company["role"]] += 1
            row["total"] += 1
    ranked = sorted(rows.values(), key=lambda row: (-row["total"], row["name"]))[
        :MAX_COMPANIES
    ]
    top = ranked[0]["total"] if ranked else 0
    for row in ranked:
        row["percent"] = round(100 * row["total"] / top) if top else 0
    return ranked


def technology_groups(events, technologies):
    groups = {}
    for event in events:
        groups.setdefault(event["technology"], []).append(event)
    return [
        {
            "technology": name,
            "tech_id": technologies[name],
            "events": sorted(
                items,
                key=lambda e: (
                    STRENGTH.index(e["evidence_level"]),
                    month_bucket(e["time"]) or "",
                ),
            ),
        }
        for name, items in sorted(
            groups.items(), key=lambda item: (-len(item[1]), item[0])
        )
    ]


def domain_label(domain):
    return "ссылка недоступна" if domain == NO_VALUE else domain


def domain_groups(sources):
    counts = Counter(source["domain"] or NO_VALUE for source in sources)
    groups, other = {}, []
    for source in sources:
        domain = source["domain"] or NO_VALUE
        if counts[domain] > 1:
            groups.setdefault(domain, []).append(source["number"])
        else:
            other.append(source["number"])
    result = [
        {"domain": domain, "label": domain_label(domain), "numbers": numbers}
        for domain, numbers in sorted(
            groups.items(), key=lambda item: (-len(item[1]), item[0])
        )
    ]
    if other:
        result.append({"domain": "прочие", "label": "прочие", "numbers": other})
    return result


def news_broad_view(presentation):
    base = news_view(presentation)
    events, sources = presentation["events"], presentation["sources"]
    months, undated, event_months = timeline(events)
    companies = company_ranking(events)
    groups = technology_groups(events, base["technologies"])
    cards = card_view_parts(presentation, groups) if "broad" in presentation else {}
    return {
        **base,
        **cards,
        "matrix": event_matrix(events),
        "stage_matrix": stage_matrix(events, base["technologies"]),
        "timeline": months,
        "undated_events": undated,
        "event_months": event_months,
        "companies": companies,
        "technology_groups": groups,
        "domain_groups": domain_groups(sources),
        "excluded_count": sum(source["decision"] == "exclude" for source in sources),
        "month_options": [{"value": m["month"], "label": m["month"]} for m in months]
        + ([{"value": NO_VALUE, "label": "дата не установлена"}] if undated else []),
        "company_bars": [
            {
                "value": c["name"],
                "label": c["name"],
                "count": c["total"],
                "percent": c["percent"],
            }
            for c in companies
        ],
    }
