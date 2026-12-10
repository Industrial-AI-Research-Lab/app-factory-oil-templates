"""Capacity sweep over the half-open intervals `[start, finish)` SAMPO assigns."""

import logging
from collections import defaultdict

from .config import E_SCHEDULING_FAILED
from .errors import PlanningRuntimeError

logger = logging.getLogger(__name__)


def validate_capacity(works, specs):
    """A work holds its resources on the half-open interval [start, finish).

    SAMPO starts the next work on the same crew exactly when the previous one finishes,
    so counting the finish day as busy would reject schedules SAMPO considers valid.
    Display duration uses the same half-open span.
    """
    limits = {(spec.id, resource.name): resource.count for spec in specs for resource in spec.resources}
    events = defaultdict(lambda: defaultdict(int))
    for work in works:
        for resource in work.resources:
            key = (work.contractor_id, resource.name)
            events[key][work.start] += resource.count
            events[key][work.finish] -= resource.count
    for key, timeline in events.items():
        used = 0
        for at in sorted(timeline):
            used += timeline[at]
            if used > limits.get(key, 0):
                logger.warning("[CONTRACTOR] id=%s resource=%s — overlapping capacity exceeded", *key)
                raise PlanningRuntimeError(E_SCHEDULING_FAILED)
