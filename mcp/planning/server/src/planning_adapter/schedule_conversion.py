
import logging
import math
from datetime import datetime

from .config import ERROR_CODES, E_INTERNAL, E_SCHEDULING_FAILED
from .conversion_helpers import coerce_datetime, parse_resources
from .errors import PlanningRuntimeError, PlanningValidationError
from .models import ScheduledWork
from .stage_validation import validate_stages

__all__ = ("convert_works", "is_domain_error")

logger = logging.getLogger(__name__)


def is_domain_error(exc: BaseException) -> bool:
    """Typed errors and legacy single-`E_*` exceptions pass through; anything else is `E_INTERNAL`."""
    return isinstance(exc, (PlanningValidationError, PlanningRuntimeError)) or (
        len(exc.args) == 1 and exc.args[0] in ERROR_CODES
    )


def _merge_function(schedule: object):
    merge = getattr(schedule, "merged_stages_datetime_df", None)
    if schedule is None or not callable(merge):
        raise RuntimeError(E_INTERNAL) from None
    return merge


def _contractor_name(raw: object) -> str | None:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    try:
        return str(raw)
    except Exception:
        raise RuntimeError(E_INTERNAL) from None


def convert_works(
    scheduled: object, activity_ids: dict[str, str], names: dict[str, str], start_dt: datetime
) -> list[ScheduledWork]:
    """Public works in input order, from the schedule's datetime dataframe; ids outside `activity_ids` are skipped.

    A missing real work or a duplicated id is `E_SCHEDULING_FAILED`; other failures are `E_INTERNAL`.
    """
    try:
        schedule = getattr(scheduled, "schedule", None)
        merge = _merge_function(schedule)
        validate_stages(schedule, set(activity_ids))
        try:
            frame = merge(start_dt)
        except (ValueError, RuntimeError) as exc:
            if is_domain_error(exc):
                raise
            raise RuntimeError(E_INTERNAL) from None
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        try:
            rows = list(frame.itertuples(index=False))
        except Exception:
            raise RuntimeError(E_INTERNAL) from None
        converted: dict[str, ScheduledWork] = {}
        for row in rows:
            task_id = getattr(row, "task_id", None)
            if not isinstance(task_id, str) or task_id not in activity_ids:
                continue
            if task_id in converted:
                raise RuntimeError(E_SCHEDULING_FAILED) from None
            try:
                start = coerce_datetime(getattr(row, "start", None))
                finish = coerce_datetime(getattr(row, "finish", None))
                resources = parse_resources(getattr(row, "workers", None))
            except (ValueError, RuntimeError):
                raise
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
            duration = (finish - start).total_seconds() / 86400.0
            if not math.isfinite(duration) or duration < 0:
                raise RuntimeError(E_INTERNAL) from None
            contractor = _contractor_name(getattr(row, "contractor", None))
            try:
                source = getattr(row, "scheduled_work_object", None)
                work = ScheduledWork(
                    id=activity_ids[task_id],
                    name=names[activity_ids[task_id]],
                    start=start,
                    finish=finish,
                    duration_days=float(duration),
                    resources=resources,
                    contractor=contractor,
                    contractor_id=getattr(source, "contractor_id", None) or None,
                )
            except Exception:
                raise RuntimeError(E_INTERNAL) from None
            converted[task_id] = work
        # Every real input work must be scheduled; a partial frame is not a successful project.
        if not converted or set(converted) != set(activity_ids):
            logger.warning("[GANTT] expected=%d actual=%d — incomplete schedule", len(activity_ids), len(converted))
            raise RuntimeError(E_SCHEDULING_FAILED) from None
        return [converted[token] for token in activity_ids]
    except (ValueError, RuntimeError):
        raise
    except Exception:
        raise RuntimeError(E_INTERNAL) from None
