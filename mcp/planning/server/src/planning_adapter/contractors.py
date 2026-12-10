
import logging
from uuid import NAMESPACE_URL, uuid5

from sampo.schemas import Contractor, Worker

from .config import E_NO_CONTRACTORS, E_RESOURCE_REQUIREMENTS_INVALID
from .contractor_models import ContractorSpec, ResourceSpec
from .errors import PlanningValidationError

logger = logging.getLogger(__name__)


def build_explicit_contractors(
    specs: list[ContractorSpec], work_graph, *, resource_catalog: set[str] | None = None
) -> list[Contractor]:
    """Validate against graph resource kinds, then preserve the supplied pools.

    No external fixed list: known kinds come from the domain estimator's graph.
    Pools are not combined: at least one contractor must satisfy each work.
    """
    if not specs:
        raise PlanningValidationError(E_NO_CONTRACTORS)
    requirements = [node.work_unit.worker_reqs for node in work_graph.nodes]
    required = {req.kind for reqs in requirements for req in reqs}
    known = required if resource_catalog is None else resource_catalog
    if not required.issubset(known):
        logger.warning("[CONTRACTOR] — resource catalog does not cover graph requirements")
        raise PlanningValidationError(E_RESOURCE_REQUIREMENTS_INVALID, "incomplete resource catalog")
    for spec in specs:
        if any(resource.name not in known for resource in spec.resources):
            logger.warning("[CONTRACTOR] id=%s — unknown resource kind", spec.id)
            raise PlanningValidationError(E_RESOURCE_REQUIREMENTS_INVALID, "unknown resource kind")
    pools = [{r.name: r.count for r in spec.resources} for spec in specs]
    for reqs in requirements:
        if not any(all(pool.get(req.kind, 0) >= req.min_count for req in reqs) for pool in pools):
            logger.warning("[CONTRACTOR] — no supplied pool satisfies a work")
            raise PlanningValidationError(E_NO_CONTRACTORS, "insufficient resources for a work")
    result = []
    for spec in specs:
        workers = {
            r.name: Worker(
                id=str(uuid5(NAMESPACE_URL, f"planning:{spec.id}:{r.name}")),
                name=r.name,
                count=r.count,
                contractor_id=spec.id,
            )
            for r in sorted(spec.resources, key=lambda item: item.name)
        }
        result.append(Contractor(id=spec.id, name=spec.name, workers=workers, equipments={}))
    return result


def proposal_from_pool(pool: Contractor) -> ContractorSpec:
    return ContractorSpec(
        id=pool.id,
        name=pool.name or "Auto contractor",
        resources=[ResourceSpec(name=name, count=worker.count) for name, worker in sorted(pool.workers.items())],
    )
