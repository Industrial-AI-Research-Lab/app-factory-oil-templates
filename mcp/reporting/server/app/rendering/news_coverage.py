import json

from .reader_labels import LABELS
from .render import TEMPLATES
from .schema import require

FUNNEL_STAGES = (
    "Выдача",
    "В окне",
    "Уникальные",
    "Кап",
    "Отобрано screener",
    "Сохранено",
    "Включено",
    "События",
)
OUTSIDE_CATALOG = "вне каталога"


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def difference(total, dropped):
    return None if total is None or dropped is None else total - dropped


def discovery_counts(raw_rows, unique_rows, dropped, returned):
    """Out-of-window rows are dropped before deduplication, so the window
    stage sits between the raw search rows and the unique candidates."""
    return [raw_rows, difference(raw_rows, dropped), unique_rows, returned]


def summed(rounds, key):
    values = [count(item.get(key)) for item in rounds]
    return None if None in values else sum(values)


def discovery_rounds(discovery):
    rounds = discovery.get("rounds") or []
    require(
        isinstance(rounds, list) and all(isinstance(item, dict) for item in rounds),
        "source.discovery.rounds",
    )
    return rounds


def funnel(discovery):
    rounds = discovery_rounds(discovery)
    rows = [
        {
            "label": f"Раунд {number}",
            "counts": discovery_counts(
                count(item.get("raw_rows")),
                count(item.get("unique_rows")),
                count(item.get("dropped_out_of_window")),
                count(item.get("returned")),
            )
            + [None] * 4,
        }
        for number, item in enumerate(rounds, start=1)
    ]
    if rounds:
        totals = discovery_counts(
            summed(rounds, "raw_rows"),
            summed(rounds, "unique_rows"),
            summed(rounds, "dropped_out_of_window"),
            summed(rounds, "returned"),
        )
    else:
        totals = discovery_counts(
            count(discovery.get("raw_rows")),
            count(discovery.get("candidates")),
            count(discovery.get("dropped_out_of_window")),
            count(discovery.get("returned")),
        )
    totals += [
        count(discovery.get(key))
        for key in ("screened_selected", "saved", "included", "events")
    ]
    rows.append({"label": "Итого", "counts": totals})
    return {
        "stages": list(FUNNEL_STAGES),
        "rows": rows,
        "screened_rejected": count(discovery.get("screened_rejected")),
    }


def merged_catalog_labels(template_labels, document):
    labels = document.get("catalog_labels") or {}
    require(
        isinstance(labels, dict)
        and all(isinstance(v, str) and v.strip() for v in labels.values()),
        "source.catalog_labels",
    )
    return {**template_labels, **labels}


def template_catalog_labels(template_version):
    style = TEMPLATES / "news" / f"{template_version}.json"
    return json.loads(style.read_text(encoding="utf-8")).get("catalog_labels", {})


def group_view(group_id, labels):
    if group_id is None:
        return None
    known = group_id in labels
    return {
        "id": group_id,
        "label": labels[group_id] if known else OUTSIDE_CATALOG,
        "known": known,
    }


def failure_view(failure):
    code = failure["code"]
    return {
        "url": failure["url"],
        "code": code,
        "label": LABELS["failure_code"].get(code, code),
        "detail": failure.get("detail"),
    }


def broad_discovery(document, labels):
    discovery = document["discovery"]
    statistics = document["statistics"]
    return {
        "card_count": statistics.get("card_count", len(document["cards"])),
        "funnel": funnel(discovery),
        "queries": [
            {**row, "group": group_view(row["domain_group"], labels)}
            for row in discovery["per_query"]
        ],
        "groups": [
            {**row, "group": group_view(row["group"], labels)}
            for row in discovery.get("per_domain_group") or []
        ],
        "failures": [
            failure_view(item) for item in document["source_bundle"]["failures"]
        ],
    }
