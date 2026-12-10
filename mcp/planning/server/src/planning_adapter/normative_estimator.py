"""SAMPO work-time estimator over a normative catalog.

SAMPO assigns resources; the time is taken from the catalog variant that fits the
assignment. No fitting variant gives Time.inf(), which SAMPO treats as infeasible.
"""

import ast
import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Type

from sampo.schemas import WorkerReq, WorkEstimationMode, WorkerProductivityMode, WorkTimeEstimator, Worker, WorkUnit
from sampo.schemas.time import Time

from .config import E_MEASUREMENT_MISMATCH, E_NORM_MISSING
from .errors import PlanningRuntimeError, PlanningValidationError
from .normative_catalog import NormativeCatalog, WorkNorm, applicable, duration_days, select_variant

__all__ = ("NormativeWorkEstimator",)

logger = logging.getLogger(__name__)

# SAMPO's boundary works: no crew, zero duration.
SERVICE_WORKS = frozenset({"start of project", "finish of project"})


def _parse_model_name(model_name) -> dict:
    """SAMPO carries the identity of a work as the `str()` of a dict; anything else identifies no work."""
    if isinstance(model_name, str):
        try:
            model_name = ast.literal_eval(model_name)
        except (ValueError, SyntaxError):
            return {}
    return model_name if isinstance(model_name, dict) else {}


def _is_service(parsed: dict, fallback_name: object = "") -> bool:
    if parsed.get("_origin") == "work" or bool(parsed.get("code")):
        return False
    # Boundary nodes carry their name in granular_name; synthetic units never carry a catalog code or work origin.
    name = str(parsed.get("name") or parsed.get("granular_name") or fallback_name or "")
    return name.split("_stage_")[0] in SERVICE_WORKS


def _base_variant(variants: Sequence) -> object:
    return min(variants, key=lambda v: (sum(v.crew.values()), v.variant_id))


class NormativeWorkEstimator(WorkTimeEstimator):
    """Resource bounds per work: with wide_bounds, min and max of each resource over the work's variants
    (some combinations inside fit no variant and estimate_time rejects them); without it, min = max = the
    variant with the smallest total crew, then the smallest variant_id.
    """

    def __init__(self, catalog: NormativeCatalog, wide_bounds: bool = False) -> None:
        self._catalog = catalog
        self._wide = wide_bounds
        self._works = {work.work_id: work for work in catalog.works}
        self.unmatched: set[str] = set()
        self.known_resources = frozenset(kind for work in catalog.works for v in work.variants for kind in v.crew)
        self._use_idle = True
        self._estimation_mode = WorkEstimationMode.Realistic
        self._productivity_mode = WorkerProductivityMode.Static

    def _norm(self, parsed: dict) -> tuple[WorkNorm, list]:
        code = parsed.get("code")
        work = self._works.get(code) if isinstance(code, str) else None
        if work is not None:
            self._require_catalog_unit(work, parsed.get("measurement"))
        variants = applicable(work.variants, parsed) if work is not None else []
        if not variants:
            raise PlanningRuntimeError(E_NORM_MISSING)
        return work, variants

    @staticmethod
    def _require_catalog_unit(work: WorkNorm, unit: object) -> None:
        """Days are per catalog unit; a row in another unit would be scaled by the wrong factor without a trace."""
        if isinstance(unit, str) and unit.strip() == work.unit.strip():
            return
        logger.warning(
            "[NORM] work_id=%s unit_given=%s -- row unit differs from the catalog unit, no conversion is done",
            work.work_id,
            "blank" if not isinstance(unit, str) or not unit.strip() else "other",
        )
        raise PlanningValidationError(E_MEASUREMENT_MISMATCH, "row unit differs from the catalog unit; no conversion")

    def find_work_resources(
        self, model_name, work_volume: float, resource_name: list[str] | None = None
    ) -> list[WorkerReq]:
        """Bounds of each crew resource; none for a service work or zero volume.

        resource_name is unused: the catalog defines the crew, and SAMPO's callers never pass it.
        """
        parsed = _parse_model_name(model_name)
        if _is_service(parsed):
            return []
        work, variants = self._norm(parsed)
        volume = max(float(work_volume), 0.0)
        if volume == 0:
            logger.warning(
                "[NORM] work_id=%s volume=0 -- no worker requirements", work.work_id
            )
            return []
        if self._wide:
            active = variants
            kinds = sorted({kind for v in active for kind in v.crew})
            low = {k: min(v.crew.get(k, 0) for v in active) for k in kinds}
            high = {k: max(v.crew.get(k, 0) for v in active) for k in kinds}
        else:
            base = _base_variant(variants)
            active = [base]
            low = high = dict(base.crew)
        reqs = []
        for kind in sorted(high):
            if high[kind] == 0:
                continue
            # Man-days of the cheapest active variant that uses this resource.
            man_days = min(duration_days(v, volume) * v.crew[kind] for v in active if v.crew.get(kind, 0) > 0)
            reqs.append(
                WorkerReq(
                    kind=kind,
                    volume=Time(int(man_days)),
                    min_count=low[kind],
                    max_count=high[kind],
                )
            )
        return reqs

    def estimate_time(self, work_unit: WorkUnit, worker_list: list[Worker]) -> Time:
        """Days of the variant selected for the assigned workers; Time.inf() if none fits."""
        parsed = _parse_model_name(getattr(work_unit, "model_name", None))
        if _is_service(parsed, getattr(work_unit, "name", "")):
            return Time(0)
        volume = float(getattr(work_unit, "volume", 0) or 0)
        work, variants = self._norm(parsed)
        if volume <= 0:
            return Time(0)
        assigned: dict[str, int] = defaultdict(int)
        for worker in worker_list or []:
            assigned[worker.name] += int(worker.count)
        candidates = variants if self._wide else [_base_variant(variants)]
        chosen = select_variant(candidates, assigned, volume)
        if chosen is None:
            self.unmatched.add(work.work_id)
            return Time.inf()
        return Time(duration_days(chosen, volume))

    def works_without_fitting_variant(
        self, works: Iterable[str | Mapping[str, str]], pools: Sequence[Mapping[str, int]]
    ) -> list[str]:
        """Catalog codes whose applicable variants all need more workers than every supplied pool holds.

        Wide bounds take the per-kind minimum over variants, so the pool check in the contractor builder can
        pass although no single variant fits. Unknown codes and empty variant sets are left to _norm.
        """
        missing: set[str] = set()
        for item in works:
            code = item if isinstance(item, str) else item.get("code")
            work = self._works.get(code) if isinstance(code, str) else None
            if work is None:
                continue
            variants = work.variants if isinstance(item, str) else applicable(work.variants, item)
            if not variants:
                continue
            if not any(
                all(pool.get(kind, 0) >= count for kind, count in variant.crew.items())
                for variant in variants
                for pool in pools
            ):
                missing.add(code)
        return sorted(missing)

    def set_estimation_mode(
        self, use_idle: bool = True, mode: WorkEstimationMode = WorkEstimationMode.Realistic
    ) -> None:
        self._use_idle, self._estimation_mode = use_idle, mode

    def set_productivity_mode(self, mode: WorkerProductivityMode = WorkerProductivityMode.Static) -> None:
        self._productivity_mode = mode

    def get_recreate_info(self) -> tuple[Type, tuple]:
        return NormativeWorkEstimator, (self._catalog, self._wide)

    def get_model_name_keys(self) -> list[str]:
        return ["name", "measurement"]
