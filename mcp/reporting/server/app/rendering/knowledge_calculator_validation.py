import math
import re

from .knowledge_facet_views import is_number, mismatch, optional_text, require, text

SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
ROW_KEYS = (
    "observation_id",
    "value",
    "unit",
    "conditions",
    "subject_node_id",
    "subject_type_id",
    "subject_label",
    "source_id",
    "fragment_id",
    "locator",
    "quote",
)
SKIPPED_KEYS = ("non_numeric", "unit", "conditions", "scanned", "total")
COMPARE_OPS = ("<", "<=", ">", ">=")


def sha256_hex(value):
    return isinstance(value, str) and bool(SHA256_HEX.fullmatch(value))


def finite_number(value):
    return is_number(value) and math.isfinite(value)


def _validate_input_spec(item):
    require(
        isinstance(item, dict)
        and text(item.get("id"))
        and text(item.get("label"))
        and optional_text(item.get("unit"))
        and item.get("source") in ("collection", "user"),
        "calculator.spec.inputs",
    )
    if item["source"] == "collection":
        binding = item.get("binding")
        require(
            isinstance(binding, dict) and text(binding.get("observation_type")),
            "calculator.spec.inputs.binding",
        )
    else:
        default, value_range = item.get("default"), item.get("range")
        require(
            is_number(default)
            and isinstance(value_range, list)
            and len(value_range) == 2
            and all(is_number(v) for v in value_range)
            and value_range[0] < value_range[1],
            "calculator.spec.inputs.range",
        )
    return item


def _validate_output_spec(item):
    require(
        isinstance(item, dict)
        and text(item.get("id"))
        and text(item.get("label"))
        and text(item.get("unit"))
        and item.get("format") in ("fixed", "scientific"),
        "calculator.spec.outputs",
    )
    return item


def _validate_threshold_spec(item, output_ids):
    require(
        isinstance(item, dict)
        and item.get("output") in output_ids
        and item.get("compare") in COMPARE_OPS
        and is_number(item.get("value"))
        and text(item.get("label"))
        and text(item.get("source")),
        "calculator.spec.thresholds",
    )
    return item


def validate_spec(document):
    spec = document.get("spec")
    require(
        isinstance(spec, dict)
        and text(spec.get("title"))
        and text(spec.get("purpose"))
        and text(spec.get("formula")),
        "calculator.spec",
    )
    inputs = spec.get("inputs")
    require(
        isinstance(inputs, list) and 1 <= len(inputs) <= 12, "calculator.spec.inputs"
    )
    for item in inputs:
        _validate_input_spec(item)
    input_ids = [item["id"] for item in inputs]
    require(len(input_ids) == len(set(input_ids)), "calculator.spec.inputs")
    outputs = spec.get("outputs")
    require(isinstance(outputs, list) and len(outputs) == 1, "calculator.spec.outputs")
    for item in outputs:
        _validate_output_spec(item)
    output_ids = {item["id"] for item in outputs}
    require(not (set(input_ids) & output_ids), "calculator.spec.outputs")
    thresholds = spec.get("thresholds", [])
    require(isinstance(thresholds, list), "calculator.spec.thresholds")
    for item in thresholds:
        _validate_threshold_spec(item, output_ids)
    return spec


def check_bindings(spec, ontology_model, calculator_id):
    if ontology_model is None:
        return
    types = {item["id"]: item for item in ontology_model["observation_types"]}
    for item in spec["inputs"]:
        if item["source"] != "collection":
            continue
        binding = item["binding"]
        observation_type = binding["observation_type"]
        declared = types.get(observation_type)
        if declared is None:
            mismatch(f"calculator.{calculator_id}.binding", observation_type)
        subject_type = binding.get("subject_type")
        if isinstance(subject_type, str) and subject_type != declared["subject_type"]:
            mismatch(f"calculator.{calculator_id}.binding", subject_type)


def _validate_skipped(value):
    require(
        isinstance(value, dict)
        and all(
            isinstance(value.get(key), int)
            and not isinstance(value.get(key), bool)
            and value.get(key, -1) >= 0
            for key in SKIPPED_KEYS
        )
        and value["scanned"] <= value["total"],
        "calculator.dataset.inputs.skipped",
    )
    return value


def _validate_row(row):
    require(
        isinstance(row, dict) and all(key in row for key in ROW_KEYS),
        "calculator.dataset.inputs.rows",
    )
    require(
        is_number(row["value"])
        and text(row["observation_id"])
        and optional_text(row["unit"])
        and isinstance(row["conditions"], dict)
        and text(row["subject_node_id"])
        and text(row["subject_type_id"])
        and text(row["subject_label"])
        and text(row["source_id"])
        and text(row["fragment_id"])
        and text(row["locator"])
        and text(row["quote"]),
        "calculator.dataset.inputs.rows",
    )
    return row


def _validate_collection_entry(entry):
    require(isinstance(entry, dict), "calculator.dataset.inputs")
    rows = entry.get("rows")
    require(isinstance(rows, list) and bool(rows), "calculator.dataset.inputs.rows")
    for row in rows:
        _validate_row(row)
    require(
        isinstance(entry.get("row_count"), int)
        and not isinstance(entry.get("row_count"), bool)
        and entry.get("row_count") >= 0,
        "calculator.dataset.inputs.row_count",
    )
    require(
        isinstance(entry.get("truncated"), bool), "calculator.dataset.inputs.truncated"
    )
    _validate_skipped(entry.get("skipped"))
    return entry


def validate_dataset(document, spec):
    dataset = document.get("dataset")
    require(isinstance(dataset, dict), "calculator.dataset")
    collection_ids = {
        item["id"] for item in spec["inputs"] if item["source"] == "collection"
    }
    inputs = dataset.get("inputs")
    require(
        isinstance(inputs, dict) and set(inputs) == collection_ids,
        "calculator.dataset.inputs",
    )
    for entry in inputs.values():
        _validate_collection_entry(entry)
    samples = dataset.get("samples")
    require(isinstance(samples, list) and bool(samples), "calculator.dataset.samples")
    output_id = spec["outputs"][0]["id"]
    for sample in samples:
        require(
            isinstance(sample, dict)
            and isinstance(sample.get("picks"), dict)
            and set(sample["picks"]) == collection_ids
            and isinstance(sample.get("inputs"), dict)
            and isinstance(sample.get("outputs"), dict)
            and is_number(sample["outputs"].get(output_id)),
            "calculator.dataset.samples",
        )
    validate_sensitivity(dataset.get("sensitivity"), spec)
    return dataset


def validate_sensitivity(sensitivity, spec):
    if sensitivity is None:
        return
    user_ids = {item["id"] for item in spec["inputs"] if item["source"] == "user"}
    require(
        isinstance(sensitivity, dict) and sensitivity.get("input_id") in user_ids,
        "calculator.dataset.sensitivity",
    )
    points = sensitivity.get("points")
    require(
        isinstance(points, list) and bool(points),
        "calculator.dataset.sensitivity.points",
    )
    for point in points:
        require(
            isinstance(point, dict)
            and finite_number(point.get("x"))
            and finite_number(point.get("y")),
            "calculator.dataset.sensitivity.points",
        )


def validate_bundle(document, collection_sha256, ontology_model):
    require(isinstance(document, dict), "calculator")
    schema_version = document.get("schema_version")
    require(
        schema_version == 1 and not isinstance(schema_version, bool),
        "calculator.schema_version",
    )
    require(document.get("kind") == "calculator", "calculator.kind")
    calculator_id = document.get("calculator_id")
    require(text(calculator_id), "calculator.calculator_id")
    require(
        document.get("collection_sha256") == collection_sha256,
        "calculator.collection_sha256",
    )
    require(sha256_hex(document.get("ontology_sha256")), "calculator.ontology_sha256")
    spec = validate_spec(document)
    check_bindings(spec, ontology_model, calculator_id)
    validate_dataset(document, spec)
    return spec
