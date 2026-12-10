from app.rendering.knowledge_print_view import print_view
from test_reader_knowledge_1_4_print import presentation_of, sized_sources


def _calculator_rows(count, ref_offset):
    return [
        {
            "observation_id": f"observation:{i}",
            "value": float(i),
            "unit": "m",
            "conditions": "",
            "subject_label": f"Row {i}",
            "source_id": "source-a" if i % 2 == 0 else "source-b",
            "source_label": "source-a" if i % 2 == 0 else "source-b",
            "ref_number": ref_offset + i,
            "quote": f"quote {i}",
            "locator": "p. 1",
        }
        for i in range(count)
    ]


def _calculator_view(row_count=15, sample_count=15, ref_offset=9000):
    rows = _calculator_rows(row_count, ref_offset)
    # Each kept sample picks a row in reverse order, so the earliest kept
    # samples reference rows past the print row cap while the latest kept
    # samples reference rows still inside it.
    samples = [
        {
            "picks": {"x": f"observation:{row_count - 1 - i}"},
            "inputs": {"x": float(i), "y": 2.0},
            "outputs": {"z": float(i) + 2.0},
        }
        for i in range(sample_count)
    ]
    return {
        "calculator_id": "synthetic",
        "title": "Синтетический калькулятор",
        "purpose": "тест печати",
        "formula": "x + y",
        "sha256": "d" * 64,
        "inputs": [
            {
                "id": "x",
                "label": "X",
                "unit": "m",
                "source": "collection",
                "default": None,
                "range": None,
                "rows": rows,
                "row_count": row_count,
                "truncated": False,
                "skipped": {
                    "non_numeric": 0,
                    "unit": 0,
                    "conditions": 0,
                    "scanned": row_count,
                    "total": row_count,
                },
            },
            {
                "id": "y",
                "label": "Y",
                "unit": "s",
                "source": "user",
                "default": 2.0,
                "range": [0.0, 10.0],
                "rows": [],
                "row_count": 0,
                "truncated": False,
                "skipped": None,
            },
        ],
        "output": {"id": "z", "label": "Z", "unit": "1", "format": "fixed"},
        "thresholds": [],
        "validity": [],
        "assumptions": [],
        "samples": samples,
        "sensitivity": None,
    }


def test_print_calculator_caps_samples_and_rows_and_resolves_a_pick_past_the_cap():
    presentation = presentation_of(sized_sources(2, 6, 2))
    calc = _calculator_view()
    presentation["calculators"] = [calc]
    presentation["refs"] = presentation["refs"] + [
        {
            "number": row["ref_number"],
            "source_id": row["source_id"],
            "fragment_id": f"calc-frag-{i}",
        }
        for i, row in enumerate(calc["inputs"][0]["rows"])
    ]
    printed = print_view(presentation)
    pcalc = printed["calculators"][0]
    assert len(pcalc["samples"]) == 10
    assert len(pcalc["inputs"][0]["rows"]) == 10
    assert pcalc["samples"][0]["picks_view"][0]["subject_label"] == "Row 14"
    assert pcalc["samples"][9]["picks_view"][0]["subject_label"] == "Row 5"
    printed_numbers = {ref["number"] for ref in printed["refs"]}
    kept_numbers = {row["ref_number"] for row in calc["inputs"][0]["rows"][:10]}
    dropped_numbers = {row["ref_number"] for row in calc["inputs"][0]["rows"][10:]}
    assert kept_numbers <= printed_numbers
    assert not (dropped_numbers & printed_numbers)


def test_print_calculator_sources_are_deduplicated_by_ref_number():
    presentation = presentation_of(sized_sources(2, 6, 2))
    calc = _calculator_view(row_count=3, sample_count=1, ref_offset=9100)
    calc["inputs"][0]["rows"][1]["ref_number"] = calc["inputs"][0]["rows"][0][
        "ref_number"
    ]
    presentation["calculators"] = [calc]
    presentation["refs"] = presentation["refs"] + [
        {
            "number": row["ref_number"],
            "source_id": row["source_id"],
            "fragment_id": f"dedupe-frag-{i}",
        }
        for i, row in enumerate(calc["inputs"][0]["rows"])
    ]
    printed = print_view(presentation)
    sources = printed["calculators"][0]["sources"]
    assert len(sources) == len({r["ref_number"] for r in calc["inputs"][0]["rows"]})
    assert len({s["ref_number"] for s in sources}) == len(sources)
