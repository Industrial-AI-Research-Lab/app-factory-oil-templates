import math
from decimal import Context, Decimal, ROUND_HALF_UP

from .knowledge_calculator_validation import validate_bundle
from .knowledge_facet_views import condition_display, require

ASSUMPTION = "assumption"
COMPARE_SYMBOLS = {"<": "<", "<=": "≤", ">": ">", ">=": "≥"}
SIGNIFICANT_DIGITS = 4
# Both "scientific" (3 decimals = 4 significant digits) and "fixed" (4
# significant digits) round to the same 4 digits; only the display differs.
_ROUNDING = Context(prec=SIGNIFICANT_DIGITS, rounding=ROUND_HALF_UP)


def _significant_digits(value):
    # ROUND_HALF_UP matches JS toPrecision/toExponential's tie break (away
    # from zero, e.g. -1234.5 -> -1235); Python's float ":e" formatting
    # rounds an exact .5 tie to even instead, disagreeing by one ULP.
    negative, digit_tuple, exponent = _ROUNDING.plus(Decimal(value)).as_tuple()
    digit_str = "".join(map(str, digit_tuple))
    if digit_str.strip("0") == "":
        return False, "0" * SIGNIFICANT_DIGITS, 0
    most_significant = exponent + len(digit_str) - 1
    return bool(negative), digit_str.ljust(SIGNIFICANT_DIGITS, "0"), most_significant


def _exponential_text(negative, digits, exponent, decimals):
    mantissa = digits[0] + ("." + digits[1 : decimals + 1] if decimals else "")
    sign = "+" if exponent >= 0 else "-"
    return ("-" if negative else "") + f"{mantissa}e{sign}{abs(exponent)}"


def calc_number(value, fmt):
    """Mirrors calc_formula.js's AppFactoryCalcFormula.format(value, spec) byte
    for byte, so a number reads the same in print as it does live."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    negative, digits, exponent = _significant_digits(value)
    if fmt == "scientific" or exponent < -6 or exponent >= SIGNIFICANT_DIGITS:
        return _exponential_text(negative, digits, exponent, SIGNIFICANT_DIGITS - 1)
    if exponent >= 0:
        whole, frac = digits[: exponent + 1], digits[exponent + 1 :]
        text = whole + ("." + frac if frac else "")
    else:
        text = "0." + "0" * (-exponent - 1) + digits
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return ("-" if negative else "") + text


def calculator_refs(document):
    refs = set()
    dataset = document.get("dataset") if isinstance(document, dict) else None
    inputs = dataset.get("inputs") if isinstance(dataset, dict) else None
    if not isinstance(inputs, dict):
        return refs
    for item in inputs.values():
        rows = item.get("rows") if isinstance(item, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            source_id, fragment_id = row.get("source_id"), row.get("fragment_id")
            if isinstance(source_id, str) and isinstance(fragment_id, str):
                refs.add((source_id, fragment_id))
    return refs


def row_condition_text(conditions, labels):
    # ": " is the calculator row convention; condition_text's " = " is the facet one.
    return "; ".join(
        f"{labels.get(key, key)}: {condition_display(value)}"
        for key, value in sorted(conditions.items())
        if value is not None
    )


def _threshold_source_label(source):
    return "допущение" if source == ASSUMPTION else f"наблюдение {source}"


def _row_view(row, labels, ref_numbers, filenames):
    source_id = row["source_id"]
    return {
        "observation_id": row["observation_id"],
        "value": row["value"],
        "unit": row["unit"],
        "conditions": row_condition_text(row["conditions"], labels),
        "subject_label": row["subject_label"],
        "source_id": source_id,
        "source_label": filenames.get(source_id, source_id),
        "ref_number": ref_numbers.get((source_id, row["fragment_id"])),
        "quote": row["quote"],
        "locator": row["locator"],
    }


def _input_view(item, dataset, labels, ref_numbers, filenames):
    if item["source"] == "collection":
        entry = dataset["inputs"][item["id"]]
        rows = [_row_view(row, labels, ref_numbers, filenames) for row in entry["rows"]]
        row_count, truncated, skipped = (
            entry["row_count"],
            entry["truncated"],
            entry["skipped"],
        )
    else:
        rows, row_count, truncated, skipped = [], 0, False, None
    return {
        "id": item["id"],
        "label": item["label"],
        "unit": item["unit"],
        "source": item["source"],
        "default": item.get("default"),
        "range": item.get("range"),
        "rows": rows,
        "row_count": row_count,
        "truncated": truncated,
        "skipped": skipped,
    }


def _threshold_view(item):
    return {
        "output": item["output"],
        "compare": item["compare"],
        "value": item["value"],
        "label": item["label"],
        "source": item["source"],
        "source_label": _threshold_source_label(item["source"]),
    }


def _sensitivity_view(sensitivity, spec_inputs):
    if sensitivity is None:
        return None
    target = next(item for item in spec_inputs if item["id"] == sensitivity["input_id"])
    return {
        "input_id": sensitivity["input_id"],
        "label": target["label"],
        "unit": target["unit"],
        "points": [
            {"x": point["x"], "y": point["y"]} for point in sensitivity["points"]
        ],
    }


def _calculator_view(document, spec, sha256, labels, ref_numbers, filenames):
    dataset = document["dataset"]
    return {
        "calculator_id": document["calculator_id"],
        "title": spec["title"],
        "purpose": spec["purpose"],
        "formula": spec["formula"],
        "sha256": sha256,
        "inputs": [
            _input_view(item, dataset, labels, ref_numbers, filenames)
            for item in spec["inputs"]
        ],
        "output": dict(spec["outputs"][0]),
        "thresholds": [_threshold_view(item) for item in spec.get("thresholds", [])],
        "validity": list(spec.get("validity", [])),
        "assumptions": list(spec.get("assumptions", [])),
        "samples": [dict(sample) for sample in dataset["samples"]],
        "sensitivity": _sensitivity_view(dataset.get("sensitivity"), spec["inputs"]),
    }


def calculators_presentation(
    calculators, collection_sha256, ontology_model, ref_numbers, filenames
):
    labels = {} if ontology_model is None else ontology_model["labels"]
    seen_ids = set()
    views = []
    for bundle in calculators:
        document = bundle["document"]
        spec = validate_bundle(document, collection_sha256, ontology_model)
        calculator_id = document["calculator_id"]
        require(calculator_id not in seen_ids, "calculator.calculator_id")
        seen_ids.add(calculator_id)
        views.append(
            _calculator_view(
                document, spec, bundle["sha256"], labels, ref_numbers, filenames
            )
        )
    return views
