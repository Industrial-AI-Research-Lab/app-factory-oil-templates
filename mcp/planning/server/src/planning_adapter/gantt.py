
import logging

from .config import E_SCHEDULING_FAILED
from .contractor_models import ContractorInfo
from .errors import PlanningRuntimeError
from .models import ScheduleResult
from .resource_usage import validate_capacity

logger = logging.getLogger(__name__)


def finish_result(result, specs=None):
    """Use authoritative ids; never recover contractor ids from display names."""
    data = result if isinstance(result, dict) else {**result.model_dump(), "works": result.works}
    works = data["works"]
    catalog = {spec.id: ContractorInfo(id=spec.id, name=spec.name) for spec in specs or []}
    for work in works:
        if work.finish < work.start:
            raise PlanningRuntimeError(E_SCHEDULING_FAILED)
        if work.contractor_id is None:
            if work.contractor is not None or work.resources:
                logger.warning("[GANTT] work=%s — assignment has no authoritative id", work.id)
                raise PlanningRuntimeError(E_SCHEDULING_FAILED)
            continue
        if specs is not None and work.contractor_id not in catalog:
            logger.warning("[GANTT] work=%s — contractor not in supplied catalog", work.id)
            raise PlanningRuntimeError(E_SCHEDULING_FAILED)
        if specs is not None:
            pool = next(spec for spec in specs if spec.id == work.contractor_id)
            capacities = {resource.name: resource.count for resource in pool.resources}
            if any(resource.count > capacities.get(resource.name, 0) for resource in work.resources):
                logger.warning("[GANTT] work=%s — assignment exceeds supplied pool", work.id)
                raise PlanningRuntimeError(E_SCHEDULING_FAILED)
        if work.contractor_id not in catalog:
            catalog[work.contractor_id] = ContractorInfo(
                id=work.contractor_id,
                name=work.contractor or work.contractor_id,
            )
        work_name = catalog[work.contractor_id].name
        if work.contractor is not None and work.contractor != work_name:
            logger.warning("[GANTT] work=%s — inconsistent contractor display name", work.id)
            raise PlanningRuntimeError(E_SCHEDULING_FAILED)
    if specs is not None:
        validate_capacity(works, specs)
    data = {
        **data,
        "contractors": [catalog[key] for key in sorted(catalog)],
        "project_end_date": max(work.finish for work in works).date(),
    }
    try:
        return ScheduleResult.model_validate(data)
    except ValueError:
        logger.warning("[GANTT] — invalid output reference or bounds")
        raise PlanningRuntimeError(E_SCHEDULING_FAILED) from None
