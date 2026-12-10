from collections import Counter

MAX_TERM_OPTIONS = 30
PRINT_PUBLICATIONS = 80
PRINT_EVENTS = 60
TERM_FIELDS = {"keyword": "keywords", "org": "companies"}


def folded(terms):
    return sorted({term.casefold() for term in terms})


def card_terms(sources):
    return {
        source["number"]: {
            facet: folded(source["card"][field]) if source["card"] else []
            for facet, field in TERM_FIELDS.items()
        }
        for source in sources
    }


def term_options(sources, field):
    counts, labels = Counter(), {}
    for source in sources:
        if source["card"] is None:
            continue
        for term in source["card"][field]:
            labels.setdefault(term.casefold(), term)
        counts.update(folded(source["card"][field]))
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [
        {"value": value, "label": f"{labels[value]} ({total})"}
        for value, total in ranked[:MAX_TERM_OPTIONS]
    ]


def print_caps(sources, events, technology_groups):
    shown_sources = min(len(sources), PRINT_PUBLICATIONS)
    shown_events = min(len(events), PRINT_EVENTS)
    cut = shown_sources < len(sources) or shown_events < len(events)
    groups = [
        {**group, "events": [e for e in group["events"] if e["number"] <= shown_events]}
        for group in technology_groups
    ]
    return {
        "publications": shown_sources,
        "events": shown_events,
        "note": (
            f"Показаны первые {shown_sources} из {len(sources)} публикаций и "
            f"{shown_events} из {len(events)} событий; полный список — в HTML-версии"
            if cut
            else None
        ),
        "technology_groups": [group for group in groups if group["events"]],
    }


def card_view_parts(presentation, technology_groups):
    sources = presentation["sources"]
    return {
        "card_facets": {
            facet: term_options(sources, field) for facet, field in TERM_FIELDS.items()
        },
        "card_terms": card_terms(sources),
        "print": print_caps(sources, presentation["events"], technology_groups),
    }
