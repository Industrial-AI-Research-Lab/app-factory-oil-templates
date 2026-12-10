import re

from .chart_layout import scatter
from .knowledge_facet_views import (
    KINDS,
    coverage_views,
    is_number,
    observation_views,
    schema_count_views,
)

MAX_CHART_POINTS = 400
NO_UNIT = "—"
# Keeps tick arithmetic inside double precision; values outside stay in the table.
CHART_MAGNITUDE = (1e-100, 1e100)


def chartable(value):
    if not is_number(value):
        return False
    low, high = CHART_MAGNITUDE
    return value == 0 or low <= abs(value) <= high


def group_views(observations, labels):
    groups = {}
    for item in observations:
        conditions = sorted(k for k, v in item["conditions"].items() if v is not None)
        group = groups.setdefault(
            (item["type"], tuple(conditions)),
            {
                "key": item["group"],
                "type": item["type"],
                "type_label": item["type_label"],
                "conditions": conditions,
                "count": 0,
                "numbers": [],
            },
        )
        group["count"] += 1
        group["numbers"].append(item["number"])
    for group in groups.values():
        group["condition_labels"] = [labels.get(c, c) for c in group["conditions"]]
        group["comparable"] = group["count"] >= 2
    return sorted(
        groups.values(), key=lambda g: (g["type_label"], -g["count"], g["key"])
    )


def gap_views(observations):
    return [
        {
            "observation_id": o["id"],
            "type_label": o["type_label"],
            "subject_label": o["subject_label"],
            "missing": o["missing_required"],
            "ref_number": o["ref_number"],
        }
        for o in observations
        if o["missing_required"]
    ]


def _x_condition(items):
    keys = {}
    for item in items:
        for key, value in item["conditions"].items():
            if chartable(value):
                keys[key] = keys.get(key, 0) + 1
    return max(sorted(keys), key=keys.get) if keys else None


def unit_slug(unit):
    return re.sub(r"[^\w]+", "-", unit.lower()).strip("-") or "unit"


def _chart_id(type_id, unit, used_ids):
    base = f"obs-{type_id}-{'none' if unit is None else unit_slug(unit)}"
    chart_id, suffix = base, 1
    while chart_id in used_ids:
        suffix += 1
        chart_id = f"{base}-{suffix}"
    used_ids.add(chart_id)
    return chart_id


def _unit_charts(items, x_key, labels, used_ids):
    by_unit = {}
    for item in items:
        if chartable(item["conditions"].get(x_key)):
            by_unit.setdefault(item["unit"] or None, []).append(item)
    for unit in sorted(by_unit, key=lambda u: (u is not None, u or "")):
        plotted = by_unit[unit]
        chart_id = _chart_id(plotted[0]["type"], unit, used_ids)
        yield {
            "id": chart_id,
            "type": plotted[0]["type"],
            "type_label": plotted[0]["type_label"],
            "unit": unit,
            "unit_text": NO_UNIT if unit is None else unit,
            "x_condition": x_key,
            "x_label": labels.get(x_key, x_key),
            "clipped": len(plotted) > MAX_CHART_POINTS,
            **scatter(
                [
                    {
                        "x": o["conditions"][x_key],
                        "y": o["value"],
                        "observation_number": o["number"],
                        "subject_label": o["subject_label"],
                        "ref_number": o["ref_number"],
                    }
                    for o in plotted[:MAX_CHART_POINTS]
                ]
            ),
        }


def chart_views(observations, labels):
    charts, notes, used_ids = [], [], set()
    for type_id in sorted({o["type"] for o in observations}):
        items = [
            o for o in observations if o["type"] == type_id and chartable(o["value"])
        ]
        x_key = _x_condition(items)
        if x_key is None:
            continue
        own = list(_unit_charts(items, x_key, labels, used_ids))
        if len(own) > 1:
            notes.append(
                f"Наблюдения типа «{own[0]['type_label']}» приведены в разных "
                "единицах; приведение единиц не выполняется."
            )
        notes += [
            f"График «{c['type_label']}, {c['unit_text']}»: показаны первые "
            f"{MAX_CHART_POINTS} наблюдений."
            for c in own
            if c["clipped"]
        ]
        charts += own
    return charts, notes


def facet_limitations(observations, ontology_model, chart_notes):
    notes = []
    if observations is not None and ontology_model is None:
        notes.append(
            "Схема онтологии не передана: наблюдения не сверены со схемой, "
            "пропуски обязательных условий не вычислены."
        )
    if observations is not None and observations["document"]["truncated"]:
        notes.append("Список наблюдений ограничен лимитом строк запроса.")
    return notes + chart_notes


def facets_presentation(
    observations, coverage, schema_counts, ontology_model, ref_numbers, filenames
):
    artifacts = {
        "observations": observations,
        "coverage": coverage,
        "schema_counts": schema_counts,
    }
    if all(artifact is None for artifact in artifacts.values()):
        return None
    labels = {} if ontology_model is None else ontology_model["labels"]
    views = (
        []
        if observations is None
        else observation_views(observations, ontology_model, ref_numbers)
    )
    charts, chart_notes = chart_views(views, labels)
    return {
        "observations": views,
        "groups": group_views(views, labels),
        "gaps": gap_views(views),
        "coverage": [] if coverage is None else coverage_views(coverage, filenames),
        "schema_counts": (
            {kind: {} for kind in KINDS}
            if schema_counts is None
            else schema_count_views(schema_counts, ontology_model)
        ),
        "charts": charts,
        "limitations": facet_limitations(observations, ontology_model, chart_notes),
        "sha256": {
            role: artifact["sha256"]
            for role, artifact in artifacts.items()
            if artifact is not None
        },
    }
