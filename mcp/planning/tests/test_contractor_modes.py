"""Contractor modes: generation of a proposal, automatic pool, one and several explicit contractors.

Offline, in the style of test_service.py: adapters are replaced by fakes, no real SAMPO scheduling,
network or database.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError


import planning_adapter.contractor_service as cs
from planning_adapter.config import PLANNING_FILE_MAX_ROWS  # noqa: E402
import planning_adapter.service as svc  # noqa: E402
from planning_adapter.config import (  # noqa: E402
    CONTRACTOR_SCALERS,
    E_NO_CONTRACTORS,
    E_OPTIONS_INVALID,
    E_RESOURCE_REQUIREMENTS_INVALID,
)
from planning_adapter.contractor_models import ContractorSpec, ResourceSpec  # noqa: E402
from planning_adapter.contractors import build_explicit_contractors  # noqa: E402
from planning_adapter.errors import PlanningValidationError  # noqa: E402
from test_service import START, install, req  # noqa: E402

URL = "https://example.invalid/data.csv"


def spec(cid, name, **resources):
    return ContractorSpec(id=cid, name=name, resources=[ResourceSpec(name=k, count=v) for k, v in resources.items()])


def install_generator(monkeypatch):
    seen = {"scalers": [], "loaded": 0, "ceilings": []}
    pool = SimpleNamespace(
        id="planning-contractor",
        name="Auto contractor",
        workers={"welder": SimpleNamespace(count=5), "crane": SimpleNamespace(count=2)},
    )

    def load(csv_url, **kw):
        seen["loaded"] += 1
        seen["ceilings"].append(kw.get("max_rows"))
        return []

    def contractors(graph, scaler):
        seen["scalers"].append(scaler)
        return [pool]

    monkeypatch.setattr(cs, "load_planning_rows", load)
    monkeypatch.setattr(cs, "load_catalog", lambda environ=None: object())
    monkeypatch.setattr(cs, "NormativeWorkEstimator", lambda catalog: SimpleNamespace())

    def build_graph(rows, estimator, max_rows=None):
        seen["ceilings"].append(max_rows)
        return SimpleNamespace(work_graph="wg")

    monkeypatch.setattr(cs, "build_work_graph", build_graph)
    monkeypatch.setattr(cs, "build_contractors", contractors)
    return seen


def test_generate_returns_stable_id_name_and_sorted_resources(monkeypatch):
    install_generator(monkeypatch)
    proposal = cs.generate_contractor(URL)
    assert isinstance(proposal, ContractorSpec)
    assert proposal.id == "planning-contractor" and proposal.name == "Auto contractor"
    assert [(r.name, r.count) for r in proposal.resources] == [("crane", 2), ("welder", 5)]


def test_generate_reads_and_builds_with_the_ceiling_of_file_mode(monkeypatch):
    """Both the table reader and the graph builder get PLANNING_FILE_MAX_ROWS, not their smaller inline default."""
    seen = install_generator(monkeypatch)
    cs.generate_contractor(URL)
    assert seen["ceilings"] == [PLANNING_FILE_MAX_ROWS, PLANNING_FILE_MAX_ROWS]


def test_generated_proposal_can_be_edited_and_passed_back(monkeypatch):
    install_generator(monkeypatch)
    proposal = cs.generate_contractor(URL)
    edited = proposal.model_copy(update={"resources": [ResourceSpec(name="welder", count=9)]})
    request = req(contractors=[edited])
    assert request.contractors[0].resources[0].count == 9


@pytest.mark.parametrize("size", ["min", "mid", "max"])
def test_generate_uses_the_requested_size(monkeypatch, size):
    seen = install_generator(monkeypatch)
    cs.generate_contractor(URL, size)
    assert seen["scalers"] == [CONTRACTOR_SCALERS[size]]


def test_generate_defaults_to_mid(monkeypatch):
    seen = install_generator(monkeypatch)
    cs.generate_contractor(URL)
    assert seen["scalers"] == [CONTRACTOR_SCALERS["mid"]]


def test_generate_rejects_unknown_size_before_loading(monkeypatch):
    seen = install_generator(monkeypatch)
    with pytest.raises(PlanningValidationError) as exc:
        cs.generate_contractor(URL, "huge")
    assert exc.value.code == E_OPTIONS_INVALID and seen["loaded"] == 0


def test_generate_hides_unexpected_failures(monkeypatch):
    install_generator(monkeypatch)
    monkeypatch.setattr(cs, "load_planning_rows", lambda *a, **k: (_ for _ in ()).throw(KeyError("secret-detail")))
    with pytest.raises(RuntimeError) as exc:
        cs.generate_contractor(URL)
    assert str(exc.value) == "E_INTERNAL"


def test_generate_without_a_catalog_is_a_configuration_failure(monkeypatch):
    monkeypatch.setattr(cs, "load_planning_rows", lambda *a, **k: [])
    with pytest.raises(RuntimeError, match="^E_NORM_CATALOG_INVALID$"):
        cs.generate_contractor(URL, environ={})


def graph(*requirements):
    nodes = [
        SimpleNamespace(work_unit=SimpleNamespace(worker_reqs=[SimpleNamespace(kind=k, min_count=n)]))
        for k, n in requirements
    ]
    return SimpleNamespace(nodes=nodes)


def test_one_sufficient_pool_is_kept_as_supplied():
    built = build_explicit_contractors(
        [spec("alpha", "Alpha", crew=3, crane=1)], graph(("crew", 3)), resource_catalog={"crew", "crane"}
    )
    assert [c.id for c in built] == ["alpha"]
    assert {name: worker.count for name, worker in built[0].workers.items()} == {"crew": 3, "crane": 1}


def test_pools_are_not_summed():
    with pytest.raises(PlanningValidationError) as exc:
        build_explicit_contractors(
            [spec("a", "A", crew=2), spec("b", "B", crew=2)], graph(("crew", 3)), resource_catalog={"crew"}
        )
    assert exc.value.code == E_NO_CONTRACTORS


def test_a_pool_below_the_requirement_fails_instead_of_growing():
    with pytest.raises(PlanningValidationError) as exc:
        build_explicit_contractors([spec("a", "A", crew=1)], graph(("crew", 2)), resource_catalog={"crew"})
    assert exc.value.code == E_NO_CONTRACTORS


def test_unknown_resource_is_rejected():
    with pytest.raises(PlanningValidationError) as exc:
        build_explicit_contractors([spec("a", "A", unicorn=1)], graph(("crew", 1)), resource_catalog={"crew"})
    assert exc.value.code == E_RESOURCE_REQUIREMENTS_INVALID


def test_empty_supply_is_rejected():
    with pytest.raises(PlanningValidationError) as exc:
        build_explicit_contractors([], graph(("crew", 1)))
    assert exc.value.code == E_NO_CONTRACTORS


def test_empty_contractor_list_is_not_the_automatic_mode():
    with pytest.raises(ValidationError):
        req(contractors=[])


def row(task_id, start, finish, workers, cid, name):
    return SimpleNamespace(
        task_id=task_id,
        start=start,
        finish=finish,
        workers=workers,
        contractor=name,
        scheduled_work_object=SimpleNamespace(contractor_id=cid),
    )


def test_without_contractors_the_automatic_pool_is_used(monkeypatch):
    items = [
        row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"crew": 1}, "planning-contractor", "Auto"),
        row("B1", datetime(2026, 1, 7), datetime(2026, 1, 8), {"crew": 1}, "planning-contractor", "Auto"),
    ]
    _, seen, _ = install(monkeypatch, items=items)
    out = svc.schedule_project(req(), project_start_date=START)
    _, _, request, _, scaler = seen["run"]
    assert request.contractors is None and scaler == CONTRACTOR_SCALERS["mid"]
    assert [(c.id, c.name) for c in out.contractors] == [("planning-contractor", "Auto")]


def test_one_explicit_contractor_is_passed_through_and_referenced(monkeypatch):
    alpha = spec("alpha", "Alpha", crew=2)
    items = [
        row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"crew": 2}, "alpha", "Alpha"),
        row("B1", datetime(2026, 1, 8), datetime(2026, 1, 9), {"crew": 1}, "alpha", "Alpha"),
    ]
    _, seen, _ = install(monkeypatch, items=items)
    out = svc.schedule_project(req(contractors=[alpha]), project_start_date=START)
    assert seen["run"][2].contractors == [alpha]  # no hidden replacement by a generated pool
    assert [(c.id, c.name) for c in out.contractors] == [("alpha", "Alpha")]
    assert {w.contractor_id for w in out.works} == {"alpha"} and {w.contractor for w in out.works} == {"Alpha"}


def test_several_contractors_are_grouped_by_id_and_loaded_separately(monkeypatch):
    alpha, beta = spec("alpha", "Alpha", crew=2), spec("beta", "Beta", crew=3)
    # The two works run at the same time; together they exceed either pool, but each stays inside its own.
    items = [
        row("A1", datetime(2026, 1, 5), datetime(2026, 1, 9), {"crew": 2}, "alpha", "Alpha"),
        row("B1", datetime(2026, 1, 5), datetime(2026, 1, 9), {"crew": 3}, "beta", "Beta"),
    ]
    _, seen, _ = install(monkeypatch, items=items)
    out = svc.schedule_project(req(contractors=[alpha, beta]), project_start_date=START)
    assert [c.id for c in seen["run"][2].contractors] == ["alpha", "beta"]
    assert [c.id for c in out.contractors] == ["alpha", "beta"]
    assert {w.id: w.contractor_id for w in out.works} == {"A1": "alpha", "B1": "beta"}


def test_work_assigned_to_a_contractor_that_was_not_supplied_is_rejected(monkeypatch):
    items = [
        row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"crew": 1}, "ghost", "Ghost"),
        row("B1", datetime(2026, 1, 7), datetime(2026, 1, 8), {"crew": 1}, "ghost", "Ghost"),
    ]
    install(monkeypatch, items=items)
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        svc.schedule_project(req(contractors=[spec("alpha", "Alpha", crew=2)]), project_start_date=START)


def test_assignment_above_the_supplied_pool_is_rejected(monkeypatch):
    items = [
        row("A1", datetime(2026, 1, 5), datetime(2026, 1, 6), {"crew": 4}, "beta", "Beta"),
        row("B1", datetime(2026, 1, 7), datetime(2026, 1, 8), {"crew": 1}, "beta", "Beta"),
    ]
    install(monkeypatch, items=items)
    with pytest.raises(RuntimeError, match="E_SCHEDULING_FAILED"):
        svc.schedule_project(req(contractors=[spec("beta", "Beta", crew=3)]), project_start_date=START)
