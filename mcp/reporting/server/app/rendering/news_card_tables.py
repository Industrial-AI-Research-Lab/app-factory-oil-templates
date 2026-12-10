from .news_broad_cards import card_index, card_view
from .news_coverage import count, discovery_rounds, group_view

CARD_KEYS = ["summary", "keywords", "relevance"]
GROUP_KEYS = ["group", "label", "saved", "included"]
ROUND_KEYS = [
    "round",
    "request_id",
    "raw_rows",
    "unique_rows",
    "dropped_out_of_window",
    "returned",
]


def carded_publications(document):
    cards = card_index(document)
    rows = []
    for publication in document["publications"]:
        card = card_view(cards.get(publication["source_id"]))
        rows.append(
            {
                **publication,
                "summary": card["summary"] if card else "",
                "keywords": "; ".join(card["keywords"]) if card else "",
                "relevance": card["relevance"] if card else "",
            }
        )
    return rows


def group_rows(discovery, catalog_labels):
    return [
        {
            "group": row["group"],
            "label": group_view(row["group"], catalog_labels)["label"],
            "saved": row["saved"],
            "included": row["included"],
        }
        for row in discovery.get("per_domain_group") or []
    ]


def round_rows(discovery):
    return [
        {
            "round": number,
            "request_id": item.get("request_id"),
            **{key: count(item.get(key)) for key in ROUND_KEYS[2:]},
        }
        for number, item in enumerate(discovery_rounds(discovery), start=1)
    ]


def card_tables(news_table, discovery, catalog_labels):
    groups = group_rows(discovery, catalog_labels)
    tables = [
        news_table(
            "discovery_groups",
            "Группы сайтов",
            GROUP_KEYS,
            groups,
            [[] for _ in groups],
        )
    ]
    if discovery_rounds(discovery):
        rounds = round_rows(discovery)
        tables.append(
            news_table(
                "discovery_rounds",
                "Раунды discovery",
                ROUND_KEYS,
                rounds,
                [[] for _ in rounds],
            )
        )
    return tables
