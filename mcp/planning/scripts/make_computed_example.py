#!/usr/bin/env python3
"""Compute a schedule 1.1 with two contractors on the real SAMPO and write it as JSON.

This example is produced by `schedule_rows` (the whole pipeline, SAMPO included) and has passed through the
`ScheduleResult` model, whose integrity rules reject an impossible schedule. Names, volumes and norms are made up:
only the shape and the arithmetic mean anything.

    python scripts/make_computed_example.py ../../docs/contracts/mcp/examples/oil-gas-schedule-computed-1.1.json

Needs the Planning environment (Python 3.10, SAMPO). Different runs differ in `execution_time` only.
"""

import json
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared_code"))

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server" / "src"))

from planning_adapter.config import PLANNING_NORMATIVE_CATALOG  # noqa: E402
from planning_adapter.models import (
    ContractorSpec,
    EnrichedUnit,
    PlanningRow,
    ResourceSpec,
    ScheduleOptions,
)  # noqa: E402
from planning_adapter.service import schedule_rows  # noqa: E402

CATALOG = {
    "schema": "normative-catalog/v1",
    "catalog_id": "example-norms",
    "version": "example",
    "works": [
        {
            "work_id": "W-EXCAVATE",
            "unit": "m3",
            "variants": [
                {
                    "variant_id": "crew",
                    "crew": {"Экскаватор": 1, "Машинист": 1},
                    "duration": {"basis": "per_unit", "days": 0.05},
                }
            ],
        },
        {
            "work_id": "W-WELD",
            "unit": "m",
            "variants": [
                {
                    "variant_id": "crew",
                    "crew": {"Сварщик": 2, "Монтажник": 1},
                    "duration": {"basis": "per_unit", "days": 0.2},
                }
            ],
        },
    ],
}
CREW = {"Экскаватор": 1, "Машинист": 1, "Сварщик": 2, "Монтажник": 1}


def rows() -> list[PlanningRow]:
    excavate = EnrichedUnit(code="W-EXCAVATE", name="Excavation", measurement="m3", category="Earthworks")
    weld = EnrichedUnit(code="W-WELD", name="Pipe welding", measurement="m", category="Pipes")
    return [
        PlanningRow(
            activity_id="E1",
            activity_name="Земляные работы, участок 1",
            volume=100,
            measurement="m3",
            enriched=excavate,
        ),
        PlanningRow(
            activity_id="E2",
            activity_name="Земляные работы, участок 2",
            volume=100,
            measurement="m3",
            enriched=excavate,
        ),
        PlanningRow(
            activity_id="S1",
            activity_name="Сварка трубопровода, участок 1",
            volume=50,
            measurement="m",
            edges=[("E1", "FS", 0)],
            enriched=weld,
        ),
        PlanningRow(
            activity_id="S2",
            activity_name="Сварка трубопровода, участок 2",
            volume=50,
            measurement="m",
            edges=[("E2", "FS", 0)],
            enriched=weld,
        ),
    ]


def contractors() -> list[ContractorSpec]:
    return [
        ContractorSpec(
            id=key, name=name, resources=[ResourceSpec(name=kind, count=count) for kind, count in CREW.items()]
        )
        for key, name in (("alpha", "Альфа"), ("beta", "Бета"))
    ]


def compute():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "catalog.json"
        path.write_text(json.dumps(CATALOG, ensure_ascii=False), encoding="utf-8")
        options = ScheduleOptions(algorithm="heft", optimization_objective="min_time", contractors=contractors())
        return schedule_rows(
            options,
            rows(),
            environ={PLANNING_NORMATIVE_CATALOG: str(path)},
            project_name="Демо: расчёт SAMPO, два подрядчика",
            project_start_date=date(2026, 1, 5),
        )


if __name__ == "__main__":
    result = compute()
    text = json.dumps(result.model_dump(mode="json", exclude={"sampo_dump", "artifact"}), ensure_ascii=False, indent=2)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
