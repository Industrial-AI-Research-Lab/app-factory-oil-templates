
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from threading import BoundedSemaphore, Event
import time

import pytest

import planning_adapter.file_mode as fm
from planning_adapter.models import ContractorInfo, ScheduleProjectRequest, ScheduleResult, ScheduledWork
from planning_mcp.boundary import run_bounded


def test_short_admission_wait_acquires_slot_freed_before_timeout(running_work, execute, wait_seconds):
    admission, expected = BoundedSemaphore(1), object()
    admission.acquire()
    running_work.result.set_result(expected)

    async def scenario():
        call = asyncio.create_task(
            execute(running_work, admission, wait_seconds, admission_timeout=wait_seconds)
        )
        await asyncio.sleep(0)
        admission.release()
        assert await asyncio.wait_for(call, timeout=wait_seconds) is expected
        assert admission.acquire(blocking=False)

    asyncio.run(scenario())


def test_env_admission_timeout_rejects_saturated_call(monkeypatch, running_work, execute, wait_seconds):
    monkeypatch.setenv("PLANNING_ADMISSION_TIMEOUT_SECONDS", "0.02")
    admission = BoundedSemaphore(1)
    admission.acquire()

    with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
        asyncio.run(execute(running_work, admission, wait_seconds, admission_timeout=None))

    assert not running_work.submitted.is_set()


def test_cancelled_admission_wait_returns_slot_when_waiter_wakes(running_work, execute, wait_seconds):
    admission = BoundedSemaphore(1)
    admission.acquire()

    async def scenario():
        call = asyncio.create_task(
            execute(running_work, admission, wait_seconds, admission_timeout=0.5)
        )
        await asyncio.sleep(0.01)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        admission.release()
        await asyncio.sleep(0.05)
        assert admission.acquire(blocking=False)
        assert not running_work.submitted.is_set()

    asyncio.run(scenario())


def test_burst_admission_wait_stays_within_budget_without_stacking(running_work, execute):
    admission = BoundedSemaphore(1)
    admission.acquire()

    async def scenario():
        loop = asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=2) as tiny_default:
            loop.set_default_executor(tiny_default)
            started = time.monotonic()
            results = await asyncio.gather(
                *(execute(running_work, admission, deadline=1.0, admission_timeout=0.12) for _ in range(8)),
                return_exceptions=True,
            )
            return time.monotonic() - started, results

    elapsed, results = asyncio.run(scenario())
    assert all(isinstance(r, RuntimeError) and str(r) == "E_SCHEDULING_FAILED" for r in results)
    assert not running_work.submitted.is_set()
    assert elapsed < 0.40


def test_deadline_exhausted_during_admission_wait_does_not_start_work(running_work, execute):
    admission = BoundedSemaphore(1)
    admission.acquire()

    async def scenario():
        call = asyncio.create_task(execute(running_work, admission, deadline=0.03, admission_timeout=0.5))
        await asyncio.sleep(0.06)
        admission.release()
        with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
            await call

    asyncio.run(scenario())
    assert not running_work.submitted.is_set()
    assert admission.acquire(blocking=False)


def test_worker_skips_execution_when_deadline_expires_while_queued_on_executor():
    blocker_started, release_blocker = Event(), Event()
    called = Event()

    with ThreadPoolExecutor(max_workers=1) as executor:
        blocker = executor.submit(lambda: (blocker_started.set(), release_blocker.wait(2.0)))
        assert blocker_started.wait(1.0)
        admission = BoundedSemaphore(1)
        try:
            with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
                asyncio.run(
                    run_bounded(
                        executor,
                        admission,
                        0.03,
                        called.set,
                        tool="generate_contractor",
                        admission_timeout=0.0,
                    )
                )
        finally:
            release_blocker.set()
            blocker.result(timeout=2.0)

    assert not called.is_set()
    assert admission.acquire(blocking=False)


@pytest.mark.parametrize("mode", ["stored", "file"])
def test_post_timeout_worker_skips_s3_write(monkeypatch, mode):
    calc_started, release_calc, calc_done = Event(), Event(), Event()
    puts = []

    class FakeS3:
        def put_object(self, **kwargs):
            puts.append(kwargs)

    def slow_schedule(request, **kwargs):
        calc_started.set()
        release_calc.wait(2.0)
        calc_done.set()
        start = datetime(2026, 1, 5, tzinfo=timezone.utc)
        finish = datetime(2026, 1, 9, tzinfo=timezone.utc)
        return ScheduleResult(
            project_name="p",
            project_start_date=date(2026, 1, 5),
            project_end_date=date(2026, 1, 9),
            contractors=[ContractorInfo(id="a", name="A")],
            algorithm="heft",
            optimization_objective="min_time",
            execution_time=0.1,
            works=[
                ScheduledWork(
                    id="W1",
                    name="w",
                    start=start,
                    finish=finish,
                    duration_days=4.0,
                    contractor="A",
                    contractor_id="a",
                )
            ],
        )

    monkeypatch.setattr(fm, "schedule_project", slow_schedule)
    env = {"PLANNING_RESULT_BUCKET": "results-bucket", "PLANNING_RESULT_PREFIX": "planning-results"}
    req = ScheduleProjectRequest(csv_url="s3://in-bucket/p.csv", algorithm="heft", optimization_objective="min_time")
    target = fm.schedule_project_stored if mode == "stored" else fm.schedule_project_file
    admission = BoundedSemaphore(1)

    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            with pytest.raises(RuntimeError, match="^E_SCHEDULING_FAILED$"):
                asyncio.run(
                    run_bounded(
                        executor,
                        admission,
                        0.05,
                        lambda r, should_abort=None: target(
                            r, environ=env, result_client=FakeS3(), should_abort=should_abort
                        ),
                        req,
                        tool="schedule_project" if mode == "stored" else "schedule_project_file",
                        admission_timeout=0.0,
                        pass_should_abort=True,
                    )
                )
            assert calc_started.wait(1.0)
        finally:
            release_calc.set()
        assert calc_done.wait(2.0)

    assert puts == []
    assert admission.acquire(blocking=False)
