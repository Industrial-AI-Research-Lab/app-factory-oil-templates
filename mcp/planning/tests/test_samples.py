"""The synthetic normative catalog must load and agree with the synthetic reference works."""

import json
from pathlib import Path


from planning_adapter.normative_catalog import NormativeCatalog  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[3] / "mcp" / "shared_code" / "samples" / "oil-gas"
CATALOG = NormativeCatalog.model_validate(json.loads((SAMPLES / "normative-catalog.json").read_text(encoding="utf-8")))
REFERENCE = {w["code"]: w for w in json.loads((SAMPLES / "reference-works.json").read_text(encoding="utf-8"))["works"]}


def test_every_norm_belongs_to_a_reference_work_with_the_same_unit():
    assert {work.work_id for work in CATALOG.works} <= set(REFERENCE)
    assert all(work.unit == REFERENCE[work.work_id]["measurement"] for work in CATALOG.works)


