"""The source unit is checked before enrichment can replace it in model_name."""

import pytest

from planning_adapter.graph_adapter import build_work_graph, validate_planning_rows
from planning_adapter.models import EnrichedUnit, PlanningRow
from planning_adapter.config import E_MEASUREMENT_MISMATCH


def test_source_unit_mismatch_is_rejected_before_the_estimator_runs():
    class Estimator:
        def find_work_resources(self, *args, **kwargs):
            pytest.fail("unit mismatch reached resource estimation")

        def estimate_time(self, *args, **kwargs):
            pytest.fail("unit mismatch reached duration estimation")

    row = PlanningRow(
        activity_id="A", activity_name="work", volume=10, measurement="m2",
        enriched=EnrichedUnit(code="N", name="standard", measurement="m3", category="civil"),
    )
    for call in (lambda: validate_planning_rows([row]), lambda: build_work_graph([row], Estimator())):
        with pytest.raises(ValueError, match=E_MEASUREMENT_MISMATCH):
            call()
