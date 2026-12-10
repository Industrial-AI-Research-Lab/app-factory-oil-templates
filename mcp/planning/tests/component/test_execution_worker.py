"""Execution with a real thread: cancellation and a responsive event loop.

These tests exercise the execution boundary, not the MCP network transport.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Event
from types import SimpleNamespace

import pytest
from planning_mcp.boundary import run_bounded


@pytest.fixture
def worker(wait_seconds):
    started, finish = Event(), Event()
    expected = object()

    def work():
        started.set()
        if not finish.wait(wait_seconds):
            raise TimeoutError("test did not release its worker")
        return expected

    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            yield SimpleNamespace(
                executor=executor,
                work=work,
                started=started,
                finish=finish,
                expected=expected,
            )
        finally:
            finish.set()


def test_worker_wait_does_not_block_the_event_loop(worker, wait_seconds):
    async def scenario():
        call = asyncio.create_task(
            run_bounded(
                worker.executor,
                BoundedSemaphore(1),
                wait_seconds,
                worker.work,
                tool="schedule_project",
            )
        )
        try:
            started = await asyncio.to_thread(worker.started.wait, wait_seconds)
            assert started, "worker did not start"
            assert (
                not call.done()
            ), "the event loop must resume while the worker is waiting"
            worker.finish.set()
            assert await asyncio.wait_for(call, timeout=wait_seconds) is worker.expected
        finally:
            worker.finish.set()
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)

    asyncio.run(scenario())


def test_cancelled_worker_keeps_capacity_until_it_exits(worker, wait_seconds):
    admission = BoundedSemaphore(1)

    async def scenario():
        call = asyncio.create_task(
            run_bounded(
                worker.executor,
                admission,
                wait_seconds,
                worker.work,
                tool="schedule_project",
            )
        )
        try:
            assert await asyncio.to_thread(
                worker.started.wait, wait_seconds
            ), "worker did not start"
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
            assert not admission.acquire(
                blocking=False
            ), "a running worker still owns the only slot"
            worker.finish.set()
            assert await asyncio.to_thread(
                admission.acquire, timeout=wait_seconds
            ), "capacity was not returned"
        finally:
            worker.finish.set()
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)

    asyncio.run(scenario())
