"""Import of the joint reference JSON into a normative catalog.

Input record:

    {"id": "90001", "job_name": "...", "measurement": "га", "hierarchy": "A || B",
     "perf": 0.1843, "resources": [{"id": "Р.ПЛТ5", "name": "...", "count": 4, "rank": 5.0, "perf": 88.4}, ...]}

Each record becomes one work with one variant "standard":
* crew: resource id -> count; counts of a repeated id are summed; rank and resource perf are ignored;
* days per unit of volume: 1 / perf;
* name, category, unit: job_name, hierarchy, measurement.
Resource display names: the first name seen for each id, or the id itself.

A record that cannot be imported is listed in the report with the reason.
"""

import math
from dataclasses import dataclass, field

from .normative_catalog import NormativeCatalog

__all__ = ("ImportReport", "import_joint_records", "reference_works")

STANDARD_VARIANT = "standard"


@dataclass
class ImportReport:
    imported: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (record id, reason)
    resources: int = 0


def _positive_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _whole(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return int(value) if value == int(value) and value > 0 else None


def _crew(resources, names: dict[str, str]) -> tuple[dict[str, int] | None, str | None]:
    if not isinstance(resources, list) or not resources:
        return None, "no resources"
    crew: dict[str, int] = {}
    for resource in resources:
        resource_id = str(resource.get("id", "")).strip() if isinstance(resource, dict) else ""
        count = _whole(resource.get("count")) if isinstance(resource, dict) else None
        if not resource_id:
            return None, "resource without id"
        if count is None:
            return None, "resource count is not a positive whole number"
        crew[resource_id] = crew.get(resource_id, 0) + count
        names.setdefault(resource_id, str(resource.get("name") or "").strip() or resource_id)
    return crew, None


def import_joint_records(
    records, *, catalog_id: str = "joint-reference", version: str = "1"
) -> tuple[NormativeCatalog, ImportReport]:
    """Build a validated catalog plus a report of everything that was skipped and why."""
    report, works, names, seen = ImportReport(), [], {}, set()
    for position, record in enumerate(records):
        record = record if isinstance(record, dict) else {}
        work_id = str(record.get("id", "")).strip() or f"#{position}"
        unit = str(record.get("measurement") or "").strip()
        title = str(record.get("job_name") or "").strip()
        local_names: dict[str, str] = {}
        crew, reason = _crew(record.get("resources"), local_names)
        if work_id.startswith("#"):
            reason = "missing id"
        elif work_id in seen:
            reason = "duplicate id"
        elif not unit or not title:
            reason = "missing name or unit"
        elif not _positive_number(record.get("perf")):
            reason = "perf is not a positive number"
        if reason:
            report.skipped.append((work_id, reason))
            continue
        seen.add(work_id)
        names.update({key: value for key, value in local_names.items() if key not in names})
        category = str(record.get("hierarchy") or "").strip() or None
        works.append(
            {
                "work_id": work_id,
                "name": title,
                "category": category,
                "unit": unit,
                "variants": [
                    {
                        "variant_id": STANDARD_VARIANT,
                        "crew": crew,
                        "duration": {"basis": "per_unit", "days": 1.0 / float(record["perf"])},
                    }
                ],
            }
        )
        report.imported += 1
        report.resources += len(crew)
    catalog = NormativeCatalog.model_validate(
        {
            "schema": "normative-catalog/v1",
            "catalog_id": catalog_id,
            "version": version,
            "works": works,
            "resource_names": names,
        }
    )
    return catalog, report


def reference_works(catalog: NormativeCatalog) -> list[dict]:
    """Reference works for semantic mapping; code is the catalog work_id."""
    return [
        {
            "code": work.work_id,
            "name": work.name or work.work_id,
            "category": work.category or "",
            "measurement": work.unit,
        }
        for work in catalog.works
    ]
