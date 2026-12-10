from .chart_layout import scatter
from .knowledge_calculators import calc_number

# The PDF must meet the render deadline at 5 000 rows; HTML and report.json
# keep every row. A chart table twin stops sooner: there is one per chart.
PRINT_ROW_LIMIT = 200
PRINT_CHART_ROW_LIMIT = 50
PRINT_CALCULATOR_ROW_LIMIT = 10
INPUT_NUMBER_FORMAT = "fixed"


def _beyond_cap(answer):
    return any(row["row_number"] > PRINT_ROW_LIMIT for row in answer["evidence"])


def _sensitivity_chart_view(calc):
    sensitivity = calc["sensitivity"]
    if sensitivity is None:
        return None
    output_format = calc["output"]["format"]
    return scatter(
        [
            {
                "x": point["x"],
                "y": point["y"],
                "x_text": calc_number(point["x"], INPUT_NUMBER_FORMAT),
                "y_text": calc_number(point["y"], output_format),
            }
            for point in sensitivity["points"]
        ]
    )


def _sample_picks(sample, calc):
    # Resolved against the full, untruncated rows: a sample kept inside the
    # first PRINT_CALCULATOR_ROW_LIMIT samples may still pick an observation
    # whose row sits past the first PRINT_CALCULATOR_ROW_LIMIT rows.
    inputs_by_id = {item["id"]: item for item in calc["inputs"]}
    picks = []
    for input_id, observation_id in sample["picks"].items():
        item = inputs_by_id[input_id]
        row = next(
            (r for r in item["rows"] if r["observation_id"] == observation_id), None
        )
        if row is not None:
            picks.append(
                {
                    "label": item["label"],
                    "subject_label": row["subject_label"],
                    "value": row["value"],
                    "unit": row["unit"],
                }
            )
    return picks


def _printed_calculator(calc):
    samples = [
        {**sample, "picks_view": _sample_picks(sample, calc)}
        for sample in calc["samples"][:PRINT_CALCULATOR_ROW_LIMIT]
    ]
    inputs = [
        {**item, "rows": item["rows"][:PRINT_CALCULATOR_ROW_LIMIT]}
        for item in calc["inputs"]
    ]
    sources = {}
    for item in inputs:
        for row in item["rows"]:
            sources.setdefault(
                row["ref_number"],
                {
                    "ref_number": row["ref_number"],
                    "source_label": row["source_label"],
                    "quote": row["quote"],
                },
            )
    return {
        **calc,
        "inputs": inputs,
        "samples": samples,
        "sources": list(sources.values()),
        "sensitivity_chart": _sensitivity_chart_view(calc),
    }


def print_view(presentation):
    """Appendix Б prints only `refs`, the fragments these slices cite, so the
    print template must iterate the slices, never the full lists: a row
    printed from a full list could cite a #ref-N the appendix lacks."""
    facets = presentation["facets"] or {}
    graph = presentation["fact_graph"]
    answers = presentation["answers"]
    calculators = [
        _printed_calculator(calc) for calc in presentation.get("calculators") or ()
    ]
    printed = {
        "edges": graph["edges"][:PRINT_ROW_LIMIT] if graph else [],
        "observations": facets.get("observations", [])[:PRINT_ROW_LIMIT],
        "gaps": facets.get("gaps", [])[:PRINT_ROW_LIMIT],
        "twins": {
            chart["id"]: chart["points"][:PRINT_CHART_ROW_LIMIT]
            for chart in facets.get("charts", [])
        },
        "query_rows": {
            query["number"]: query["rows"][:PRINT_ROW_LIMIT]
            for query in presentation["queries"]
        },
        "calculators": calculators,
    }
    cited = {number for answer in answers for number in answer["ref_numbers"]}
    cited |= {
        row["ref_number"]
        for answer in answers
        if answer["query_number"]
        for row in answer["evidence"]
    }
    cited |= {
        item["ref_number"]
        for key in ("edges", "observations", "gaps")
        for item in printed[key]
    }
    cited |= {p["ref_number"] for points in printed["twins"].values() for p in points}
    cited |= {r["ref_number"] for rows in printed["query_rows"].values() for r in rows}
    cited |= {
        source["ref_number"] for calc in calculators for source in calc["sources"]
    }
    return {
        **printed,
        "refs": [ref for ref in presentation["refs"] if ref["number"] in cited],
        "rows_beyond_cap": {a["number"]: _beyond_cap(a) for a in answers},
        "row_limit": PRINT_ROW_LIMIT,
    }
