"""`generate_contractor` must accept the projects that `schedule_project_file` accepts, not only the inline-mode limit.

A project over the inline limit must still get a proposal to edit and pass on to `schedule_project_file`. Real
parsing, real graph building and the real SAMPO pool generator; only the storage client is a fake. The production
ceiling is not exercised here because building that graph is slow, so the test lowers the ceiling and checks that it is
the one in use.
"""

import csv
import io
import json

import pytest

pytest.importorskip("sampo")

from planning_adapter import contractor_service  # noqa: E402
from planning_adapter.config import (  # noqa: E402
    E_LIMIT_ROWS,
    PLANNING_CSV_ALLOWED_S3_BUCKETS,
    PLANNING_FILE_MAX_ROWS,
    PLANNING_MAX_ROWS,
    PLANNING_NORMATIVE_CATALOG,
)
from planning_adapter.contractor_service import generate_contractor  # noqa: E402

CATALOG = {
    "schema": "normative-catalog/v1",
    "catalog_id": "limits",
    "version": "1",
    "works": [
        {
            "work_id": "W-WELD",
            "unit": "m",
            "variants": [
                {"variant_id": "a", "crew": {"welder": 2, "fitter": 1}, "duration": {"basis": "per_unit", "days": 0.2}}
            ],
        }
    ],
}
STRUCTURE = '[["O1", "Object", 1, 1], ["S1", "Section", 2, 1]]'


def table(works: int) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(["activity_id", "activity_name", "volume", "measurement", "structure", "edges", "granular_unit"])
    unit = json.dumps({"code": "W-WELD", "name": "Pipe welding", "measurement": "m", "category": "Pipes"})
    for index in range(works):
        writer.writerow([f"W{index}", f"Welding {index}", 50.0, "m", STRUCTURE, "[]", unit])
    return out.getvalue().encode()


class Body:
    def __init__(self, data):
        self.data = data

    def iter_content(self, size=65536):
        yield self.data

    def close(self):
        pass


class Storage:
    def __init__(self, data):
        self.data = data

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self.data)}

    def get_object(self, Bucket, Key):
        return {"Body": Body(self.data)}


@pytest.fixture
def environment(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
    return {PLANNING_NORMATIVE_CATALOG: str(catalog), PLANNING_CSV_ALLOWED_S3_BUCKETS: "inputs"}


def propose(environment, works):
    return generate_contractor("s3://inputs/project.csv", environ=environment, s3_client=Storage(table(works)))


@pytest.mark.parametrize("works", [PLANNING_MAX_ROWS, PLANNING_MAX_ROWS + 1])
def test_a_project_over_the_inline_limit_now_gets_a_proposal(environment, works):
    """A project over the inline limit must get a proposal, not E_LIMIT_ROWS."""
    proposal = propose(environment, works)
    assert proposal.id == "planning-contractor" and {resource.name for resource in proposal.resources} == {
        "welder",
        "fitter",
    }


def test_the_ceiling_in_use_is_the_one_of_file_mode_and_a_project_one_work_over_it_is_refused(environment, monkeypatch):
    assert contractor_service.PLANNING_FILE_MAX_ROWS == PLANNING_FILE_MAX_ROWS
    monkeypatch.setattr(contractor_service, "PLANNING_FILE_MAX_ROWS", 300)
    assert propose(environment, 300).id == "planning-contractor"
    with pytest.raises(ValueError, match=E_LIMIT_ROWS):
        propose(environment, 301)


def test_a_table_over_the_real_ceiling_is_refused_before_any_graph_is_built(environment):
    with pytest.raises(ValueError, match=E_LIMIT_ROWS):
        propose(environment, PLANNING_FILE_MAX_ROWS + 1)
