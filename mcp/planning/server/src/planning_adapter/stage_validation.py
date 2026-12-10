"""Check raw stages before SAMPO's lossy merged dataframe conversion."""

import logging
from collections import defaultdict
from datetime import datetime, timedelta

from .config import E_INTERNAL, E_SCHEDULING_FAILED
from .conversion_helpers import parse_resources
from .errors import PlanningRuntimeError

logger = logging.getLogger(__name__)


def validate_stages(schedule, input_ids):
    from sampo.api.const import STAGE_SEP

    frame = getattr(schedule, "full_schedule_df", None)
    if frame is None:
        logger.warning("[GANTT] — raw schedule missing; stage integrity cannot be established")
        raise PlanningRuntimeError(E_INTERNAL)
    groups = defaultdict(list)
    for row in frame.itertuples(index=False):
        task_id = row.task_id
        # Use SAMPO's versioned separator, not a guessed naming convention.
        original_id = task_id if task_id in input_ids else task_id.split(STAGE_SEP)[0]
        if original_id not in input_ids:
            continue
        source = row.scheduled_work_object
        resources = tuple((item.name, item.count) for item in parse_resources(row.workers))
        signature = (getattr(source, "contractor_id", None) or None, getattr(row, "contractor", None), resources)
        groups[original_id].append((row.start, row.finish, signature))
    for original_id, stages in groups.items():
        stages.sort(key=lambda item: item[0])
        signature = stages[0][2]
        previous_finish = None
        for start, finish, current in stages:
            step = timedelta(days=1) if isinstance(finish, datetime) else 1
            if (
                finish < start
                or current != signature
                or (previous_finish is not None and start != previous_finish + step)
            ):
                logger.warning("[GANTT] work=%s — stages cannot be represented losslessly in schema 1.1", original_id)
                raise PlanningRuntimeError(E_SCHEDULING_FAILED)
            previous_finish = finish
