"""Request boundary and bounded execution shared by every Planning tool.

Two jobs, each in one place instead of one copy per tool:

* `build_request` validates tool arguments with the same safe codes everywhere;
* `run_bounded` runs the blocking planning work on the server's worker pool and *awaits* it, so a slow
  dependency (database, storage) delays only its own call and never the event loop that serves every client.
"""

import asyncio
from collections import deque
import logging
import math
import os
import threading
import time

from pydantic import ValidationError

from planning_adapter import (
    E_INTERNAL,
    E_OPTIONS_INVALID,
    E_SCHEDULING_FAILED,
    E_URL_INVALID,
    ScheduleProjectRequest,
)
from planning_adapter.config import ERROR_CODES
from planning_adapter.errors import PlanningRuntimeError, PlanningValidationError

logger = logging.getLogger(__name__)

__all__ = ("build_request", "run_bounded")


def build_request(**fields) -> ScheduleProjectRequest:
    """Validate at the transport edge: a bad URL is `E_URL_INVALID`, any other bad field `E_OPTIONS_INVALID`."""
    try:
        return ScheduleProjectRequest(**fields)
    except ValidationError as exc:
        try:
            errors = exc.errors()
            loc = errors[0].get("loc", ()) if errors else ()
            field = loc[0] if loc else None
        except Exception:
            raise ValueError(E_OPTIONS_INVALID) from None
        if field == "csv_url":
            raise ValueError(E_URL_INVALID) from None
        raise ValueError(E_OPTIONS_INVALID) from None
    except ValueError:
        raise ValueError(E_OPTIONS_INVALID) from None
    except Exception:
        raise RuntimeError(E_INTERNAL) from None


ADMISSION_TIMEOUT_ENV = "PLANNING_ADMISSION_TIMEOUT_SECONDS"
DEFAULT_ADMISSION_TIMEOUT_SECONDS = 5.0
_MAX_ADMISSION_TIMEOUT_SECONDS = 60.0
_ADMISSION_POLL_SECONDS = 0.01

_WAITERS_LOCK = threading.Lock()
_WAITERS: dict[int, deque[list]] = {}


def _resolve_admission_timeout(override: float | None) -> float:
    if override is not None:
        value = float(override)
        return 0.0 if not math.isfinite(value) else max(0.0, min(value, _MAX_ADMISSION_TIMEOUT_SECONDS))
    try:
        value = float(os.environ.get(ADMISSION_TIMEOUT_ENV, ""))
    except ValueError:
        return DEFAULT_ADMISSION_TIMEOUT_SECONDS
    if not math.isfinite(value):
        return DEFAULT_ADMISSION_TIMEOUT_SECONDS
    return max(0.0, min(value, _MAX_ADMISSION_TIMEOUT_SECONDS))


def _is_safe_domain_error(exc: BaseException) -> bool:
    if isinstance(exc, (PlanningValidationError, PlanningRuntimeError)):
        return True
    return isinstance(exc, (ValueError, RuntimeError)) and len(exc.args) == 1 and exc.args[0] in ERROR_CODES


def _notify_admission_waiter(admission) -> None:
    key = id(admission)
    while True:
        target = None
        with _WAITERS_LOCK:
            waiters = _WAITERS.get(key)
            if not waiters:
                return
            for entry in waiters:
                if not entry[2]:
                    entry[2] = True
                    target = entry
                    break
        if target is None:
            return
        loop, event, _ = target
        try:
            loop.call_soon_threadsafe(event.set)
            return
        except RuntimeError:
            continue


def _release_admission(admission) -> None:
    admission.release()
    _notify_admission_waiter(admission)


async def _acquire_admission(admission, deadline_monotonic: float) -> bool:
    if admission.acquire(blocking=False):
        return True
    if deadline_monotonic - time.monotonic() <= 0.0:
        return False

    loop = asyncio.get_running_loop()
    event = asyncio.Event()
    entry = [loop, event, False]
    key = id(admission)
    with _WAITERS_LOCK:
        _WAITERS.setdefault(key, deque()).append(entry)

    acquired = False
    try:
        while True:
            if admission.acquire(blocking=False):
                acquired = True
                return True
            remaining = deadline_monotonic - time.monotonic()
            if remaining <= 0.0:
                return False
            with _WAITERS_LOCK:
                event.clear()
                entry[2] = False
            if admission.acquire(blocking=False):
                acquired = True
                return True
            try:
                await asyncio.wait_for(event.wait(), timeout=min(remaining, _ADMISSION_POLL_SECONDS))
            except asyncio.TimeoutError:
                continue
    finally:
        should_forward = False
        with _WAITERS_LOCK:
            waiters = _WAITERS.get(key)
            if waiters is not None:
                try:
                    waiters.remove(entry)
                except ValueError:
                    pass
                if not waiters:
                    _WAITERS.pop(key, None)
            should_forward = (not acquired) and (entry[2] or event.is_set())
        if should_forward:
            _notify_admission_waiter(admission)


async def run_bounded(
    executor,
    admission,
    deadline_seconds,
    func,
    *args,
    tool: str,
    admission_timeout: float | None = None,
    pass_should_abort: bool = False,
):
    """Run `func(*args)` on `executor` within `deadline_seconds`; never block the event loop.

    * non-positive deadline or no free admission slot within `admission_timeout`
      (`PLANNING_ADMISSION_TIMEOUT_SECONDS`, default 5 s): `E_SCHEDULING_FAILED`;
    * deadline exhausted before execution starts: `E_SCHEDULING_FAILED` without starting `func`;
    * deadline exceeded while running: `E_SCHEDULING_FAILED`; the abort signal is set so post-compute
      writes can be skipped, and the slot is released only when the worker thread finishes;
    * cancellation sets the same abort signal and holds the slot until the worker exits;
    * `ValueError`/`RuntimeError` from the work pass through (they carry safe `E_*` codes), anything else
      becomes `E_INTERNAL`.
    """
    total_deadline = float(deadline_seconds)
    if not math.isfinite(total_deadline) or total_deadline <= 0.0:
        logger.warning(
            "[PLANNING_MCP][TOOL] tool=%s deadline_seconds=%s -- non-positive deadline",
            tool,
            deadline_seconds,
        )
        raise RuntimeError(E_SCHEDULING_FAILED) from None
    call_started = time.monotonic()
    call_deadline = call_started + total_deadline
    wait_budget = min(_resolve_admission_timeout(admission_timeout), total_deadline)
    if not await _acquire_admission(admission, call_started + wait_budget):
        logger.warning("[PLANNING_MCP][TOOL] tool=%s -- workers at capacity", tool)
        raise RuntimeError(E_SCHEDULING_FAILED) from None
    future = None
    aborted = threading.Event()
    completed = False

    def should_abort() -> bool:
        return aborted.is_set() or time.monotonic() >= call_deadline

    def _run_if_live():
        if should_abort():
            raise RuntimeError(E_SCHEDULING_FAILED)
        if pass_should_abort:
            return func(*args, should_abort=should_abort)
        return func(*args)

    try:
        remaining_deadline = call_deadline - time.monotonic()
        if remaining_deadline <= 0.0:
            logger.warning(
                "[PLANNING_MCP][TOOL] tool=%s deadline_seconds=%s -- deadline exhausted before execution",
                tool,
                deadline_seconds,
            )
            raise RuntimeError(E_SCHEDULING_FAILED) from None
        try:
            future = executor.submit(_run_if_live)
        except Exception as exc:
            logger.error("[PLANNING_MCP][TOOL] tool=%s error_type=%s -- submit failed", tool, type(exc).__name__)
            raise RuntimeError(E_INTERNAL) from None
        waiter = asyncio.wrap_future(future)
        done, _ = await asyncio.wait({waiter}, timeout=remaining_deadline)
        if not done:
            aborted.set()
            waiter.cancel()
            logger.warning(
                "[PLANNING_MCP][TOOL] tool=%s deadline_seconds=%s -- deadline exceeded", tool, deadline_seconds
            )
            raise RuntimeError(E_SCHEDULING_FAILED) from None
        try:
            result = waiter.result()
        except (ValueError, RuntimeError) as exc:
            if _is_safe_domain_error(exc):
                raise
            logger.error("[PLANNING_MCP][TOOL] tool=%s error_type=%s -- unexpected failure", tool, type(exc).__name__)
            raise RuntimeError(E_INTERNAL) from None
        except Exception as exc:
            logger.error("[PLANNING_MCP][TOOL] tool=%s error_type=%s -- unexpected failure", tool, type(exc).__name__)
            raise RuntimeError(E_INTERNAL) from None
        completed = True
        return result
    finally:
        if not completed:
            aborted.set()
        if future is None or future.done() or future.cancel():
            _release_admission(admission)
        else:
            future.add_done_callback(lambda _: _release_admission(admission))
