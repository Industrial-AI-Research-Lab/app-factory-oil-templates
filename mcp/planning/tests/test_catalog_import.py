"""Joint reference JSON import; JOINT_CATALOG_PATH selects the real file (never committed) over the synthetic one."""

import json
import math
import os
from datetime import date
from pathlib import Path

import pytest


from planning_adapter.catalog_import import import_joint_records, reference_works  # noqa: E402
from planning_adapter.config import PLANNING_NORMATIVE_CATALOG  # noqa: E402
from planning_adapter.normative_catalog import (
    duration_days,
    load_catalog,
    select_variant,
)  # noqa: E402

NAN = float("nan")


def record(**changes):
    base = {
        "job_name": "Устройство основания под площадку",
        "id": "90001",
        "measurement": "га",
        "hierarchy": "Земляные работы || Основания",
        "perf": 0.25,
        "resources": [
            {"id": "Р.ПЛТ5", "name": "Плотник", "count": 4, "rank": 5.0, "perf": 88.4},
            {"id": "М.ЭКС6", "name": "Машинист экскаватора", "count": 1, "rank": 4.0, "perf": 9.215},
            {"id": "4.1.7.2", "name": "Экскаватор гусеничный", "count": 1, "rank": NAN, "perf": 9.215},
        ],
    }
    return {**base, **changes}


def test_one_record_becomes_one_work_with_one_standard_crew():
    catalog, report = import_joint_records([record()], catalog_id="x", version="v")
    work = catalog.works[0]
    assert (report.imported, report.skipped, report.resources) == (1, [], 3)
    assert (work.work_id, work.unit, work.name, work.category) == (
        "90001",
        "га",
        "Устройство основания под площадку",
        "Земляные работы || Основания",
    )
    variant = work.variants[0]
    assert variant.variant_id == "standard"
    assert variant.crew == {"Р.ПЛТ5": 4, "М.ЭКС6": 1, "4.1.7.2": 1}  # people and equipment, keyed by id
    assert (variant.duration.basis, variant.duration.days) == ("per_unit", 4.0)  # 1 / perf
    assert catalog.resource_names["4.1.7.2"] == "Экскаватор гусеничный"


def test_time_for_a_volume_follows_perf_per_shift():
    catalog, _ = import_joint_records([record(perf=0.25)])
    variant = catalog.works[0].variants[0]
    crew = variant.crew
    assert select_variant(catalog.works[0].variants, crew, 3).variant_id == "standard"
    assert duration_days(variant, 3) == 12  # 3 ha at 0.25 ha per shift
    assert duration_days(variant, 0.1) == 1  # never rounded down to 0


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"perf": 0}, "perf"),
        ({"perf": NAN}, "perf"),
        ({"perf": None}, "perf"),
        ({"perf": True}, "perf"),
        ({"resources": []}, "no resources"),
        ({"resources": None}, "no resources"),
        ({"resources": [{"id": "Р.А", "name": "a", "count": 0}]}, "count"),
        ({"resources": [{"id": "Р.А", "name": "a", "count": 1.5}]}, "count"),
        ({"resources": [{"id": "Р.А", "name": "a", "count": True}]}, "count"),
        ({"resources": [{"id": "", "name": "a", "count": 1}]}, "without id"),
        ({"measurement": ""}, "name or unit"),
        ({"job_name": " "}, "name or unit"),
        ({"id": ""}, "missing id"),
    ],
)
def test_unusable_records_are_reported_with_a_reason(changes, reason):
    catalog, report = import_joint_records([record(), record(**{"id": "2", **changes})])
    assert catalog.works[0].work_id == "90001" and report.imported == 1
    assert len(report.skipped) == 1 and reason in report.skipped[0][1]


def test_duplicate_ids_and_repeated_resources():
    catalog, report = import_joint_records(
        [
            record(),
            record(),
            record(id="3", resources=[{"id": "Р.А", "name": "a", "count": 1}, {"id": "Р.А", "name": "a", "count": 2}]),
        ]
    )
    assert [work.work_id for work in catalog.works] == ["90001", "3"]
    assert report.skipped == [("90001", "duplicate id")]
    assert catalog.works[1].variants[0].crew == {"Р.А": 3}


def test_whole_valued_floats_are_accepted_as_counts():
    catalog, _ = import_joint_records([record(resources=[{"id": "Р.А", "name": "a", "count": 2.0}])])
    assert catalog.works[0].variants[0].crew == {"Р.А": 2}


def test_same_name_in_different_sections_stays_two_works():
    catalog, report = import_joint_records([record(id="1", hierarchy="ГПА-16"), record(id="2", hierarchy="ГПА-32")])
    assert report.imported == 2 and {w.category for w in catalog.works} == {"ГПА-16", "ГПА-32"}


def test_reference_list_comes_from_the_same_source_as_the_norms():
    catalog, _ = import_joint_records([record()])
    assert reference_works(catalog) == [
        {
            "code": "90001",
            "name": "Устройство основания под площадку",
            "category": "Земляные работы || Основания",
            "measurement": "га",
        }
    ]


def test_catalog_survives_a_json_round_trip_and_env_loading(tmp_path):
    catalog, _ = import_joint_records([record()])
    path = tmp_path / "catalog.json"
    path.write_text(catalog.model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8")
    assert load_catalog({PLANNING_NORMATIVE_CATALOG: str(path)}) == catalog


SYNTHETIC = Path(__file__).resolve().parents[2] / "shared_code" / "samples" / "oil-gas" / "joint-reference-synthetic.json"
JOINT = Path(os.environ.get("JOINT_CATALOG_PATH") or SYNTHETIC)  # the real file only when the operator names it


def test_reference_file_is_fully_imported_and_selectable():
    records = json.loads(JOINT.read_text(encoding="utf-8"))
    catalog, report = import_joint_records(records)
    assert report.imported + len(report.skipped) == len(records)
    assert report.imported >= 0.99 * len(records), report.skipped[:5]
    step = max(1, len(catalog.works) // 40)
    by_id = {r["id"]: r for r in records}
    for work in catalog.works[::step]:
        crew = work.variants[0].crew
        assert select_variant(work.variants, crew, 100).variant_id == "standard"
        expected = max(1, math.ceil(100 / by_id[work.work_id]["perf"]))
        assert duration_days(work.variants[0], 100) == expected


@pytest.mark.parametrize("algorithm", ["heft", "genetic"])
def test_reference_works_schedule_on_the_real_sampo(tmp_path, algorithm):
    pytest.importorskip("sampo")
    from planning_adapter.models import EnrichedUnit, PlanningRow, ScheduleOptions
    from planning_adapter.service import schedule_rows

    records = json.loads(JOINT.read_text(encoding="utf-8"))
    catalog, _ = import_joint_records(records)
    path = tmp_path / "catalog.json"
    path.write_text(catalog.model_dump_json(by_alias=True, exclude_none=True), encoding="utf-8")
    works = [w for w in catalog.works if len(w.variants[0].crew) >= 3][:5]
    rows = [
        PlanningRow(
            activity_id=w.work_id,
            activity_name=w.name,
            volume=10.0,
            measurement=w.unit,
            edges=[(works[0].work_id, "FS", 0)] if i else [],
            enriched=EnrichedUnit(code=w.work_id, name=w.name, measurement=w.unit, category=w.category or ""),
        )
        for i, w in enumerate(works)
    ]
    options = {"genetic_generations": 3} if algorithm == "genetic" else {}
    result = schedule_rows(
        ScheduleOptions(algorithm=algorithm, optimization_objective="min_time", **options),
        rows,
        environ={PLANNING_NORMATIVE_CATALOG: str(path)},
        project_start_date=date(2026, 1, 5),
    )
    per_unit = {w.work_id: w.variants[0].duration.days for w in works}
    assert [w.id for w in result.works] == [w.work_id for w in works]
    for scheduled in result.works:
        assert scheduled.duration_days == max(1, math.ceil(10.0 * per_unit[scheduled.id]))


def test_the_committed_synthetic_reference_imports_cleanly():
    """The synthetic reference stands in for the real file: same layout, every record importable."""
    records = json.loads(SYNTHETIC.read_text(encoding="utf-8"))
    catalog, report = import_joint_records(records)
    assert (report.imported, report.skipped) == (len(records), []) and len(records) >= 200
    assert any(math.isnan(r["rank"]) for rec in records for r in rec["resources"]), "equipment has no rank, as in the real file"
    assert {work.unit for work in catalog.works} >= {"шт", "км", "м", "м2", "м3"}
    assert len(reference_works(catalog)) == len(records)
