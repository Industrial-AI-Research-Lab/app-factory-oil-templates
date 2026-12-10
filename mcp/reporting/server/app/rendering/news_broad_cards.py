from .news_coverage import broad_discovery
from .schema import require


def card_index(document):
    cards = document["cards"]
    require(
        isinstance(cards, list)
        and all(
            isinstance(c, dict) and isinstance(c.get("source_id"), str) for c in cards
        ),
        "source.cards",
    )
    return {card["source_id"]: card for card in cards}


def texts(value, field):
    require(
        isinstance(value, list) and all(isinstance(item, str) for item in value),
        f"source.cards[].{field}",
    )
    return list(value)


def card_view(card):
    if card is None:
        return None
    require(
        isinstance(card["summary"], str) and isinstance(card["relevance"], str),
        "source.cards[]",
    )
    entities = card["entities"]
    return {
        "relevance": card["relevance"],
        "summary": card["summary"],
        "keywords": texts(card["keywords"], "keywords"),
        "companies": texts(entities["companies"], "entities"),
        "other_entities": [
            *texts(entities["products"], "entities"),
            *texts(entities["objects"], "entities"),
            *texts(entities["technologies"], "entities"),
        ],
        "limitations": texts(card["limitations"], "limitations"),
    }


def signed(views, items):
    return [
        {**view, "signed": bool(item.get("quote_receipt"))}
        for view, item in zip(views, items, strict=True)
    ]


def with_cards(presentation, document, catalog_labels):
    """Kept apart from news_presentation: a broad document without `cards`
    must keep rendering byte-identically to its pre-card output."""
    cards = card_index(document)
    publications = {item["source_id"]: item for item in document["publications"]}
    broad = broad_discovery(document, catalog_labels)
    return {
        **presentation,
        "sources": [
            {
                **source,
                "card": card_view(cards.get(source["source_id"])),
                "evidence": signed(
                    source["evidence"], publications[source["source_id"]]["evidence"]
                ),
            }
            for source in presentation["sources"]
        ],
        "events": [
            {**view, "evidence": signed(view["evidence"], event["evidence"])}
            for view, event in zip(
                presentation["events"], document["events"], strict=True
            )
        ],
        "limitations": list(document["limitations"])
        + [
            f"Не удалось извлечь источник: {item['url']} ({item['label']})"
            for item in broad["failures"]
        ],
        "broad": broad,
    }
