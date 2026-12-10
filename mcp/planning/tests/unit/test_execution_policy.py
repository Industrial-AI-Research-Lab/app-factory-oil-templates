"""Execution decisions: safe failures and admission until running work finishes."""

import asyncio
from threading import BoundedSemaphore

import pytest


def test_success_returns_the_result_and_releases_capacity(running_work, execute, wait_seconds):
    admission, expected = BoundedSemaphore(1), object()
    running_work.result.set_result(expected)

    assert asyncio.run(execute(running_work, admission, wait_seconds)) is expected
    assert admission.acquire(blocking=False)


@pytest.mark.parametrize(
    "failure,expected_type,expected_code",
    [
        (ValueError("E_OPTIONS_INVALID"), ValueError, "E_OPTIONS_INVALID"),
        (RuntimeError("E_SCHEDULING_FAILED"), RuntimeError, "E_SCHEDULING_FAILED"),
        (ValueError("private pydantic detail"), RuntimeError, "E_INTERNAL"),
        (RuntimeError("private shutdown detail"), RuntimeError, "E_INTERNAL"),
        (OSError("private dependency details"), RuntimeError, "E_INTERNAL"),
    ],
    ids=["validation", "domain", "non-domain-value", "non-domain-runtime", "unexpected"],
)
def test_failure_returns_a_safe_code_and_releases_capacity(
    running_work, execute, wait_seconds, failure, expected_type, expected_code
):
    admission = BoundedSemaphore(1)
    running_work.result.set_exception(failure)

    with pytest.raises(expected_type) as error:
        asyncio.run(execute(running_work, admission, wait_seconds))

    assert str(error.value) == expected_code
    assert admission.acquire(blocking=False)


def test_saturation_rejects_the_call_without_starting_work(running_work, execute, wait_seconds):
    admission = BoundedSemaphore(1)
    admission.acquire()

    with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
        asyncio.run(execute(running_work, admission, wait_seconds))

    assert not running_work.submitted.is_set()


def test_expired_deadline_holds_capacity_until_running_work_finishes(running_work, execute):
    admission = BoundedSemaphore(1)

    with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
        asyncio.run(execute(running_work, admission, deadline=0.01))

    assert running_work.submitted.is_set()
    assert not admission.acquire(blocking=False)
    running_work.result.set_result(None)
    assert admission.acquire(blocking=False)


@pytest.mark.parametrize("deadline", [0, -1.0, float("nan")], ids=["zero", "negative", "nan"])
def test_non_positive_deadline_rejects_without_starting_work(running_work, execute, deadline):
    admission = BoundedSemaphore(1)

    with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
        asyncio.run(execute(running_work, admission, deadline=deadline))

    assert not running_work.submitted.is_set()
    assert admission.acquire(blocking=False)


def test_cancellation_holds_capacity_until_running_work_finishes(
    running_work, execute, wait_seconds
):
    admission = BoundedSemaphore(1)

    async def scenario():
        call = asyncio.create_task(execute(running_work, admission, wait_seconds))
        try:
            await asyncio.wait_for(running_work.submitted.wait(), timeout=wait_seconds)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
            assert not admission.acquire(blocking=False)
            running_work.result.set_result(None)
            assert admission.acquire(blocking=False)
        finally:
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)

    asyncio.run(scenario())
