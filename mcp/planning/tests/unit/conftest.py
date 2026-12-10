
import asyncio
from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from planning_mcp.boundary import run_bounded


@pytest.fixture
def running_work():
    result, submitted = Future(), asyncio.Event()
    result.set_running_or_notify_cancel()

    def submit(*args):
        submitted.set()
        return result

    return SimpleNamespace(
        executor=SimpleNamespace(submit=submit), result=result, submitted=submitted
    )


@pytest.fixture
def execute():
    def _run(work, admission, deadline, *, admission_timeout=0.0):
        return run_bounded(
            work.executor,
            admission,
            deadline,
            lambda: None,
            tool="schedule_project",
            admission_timeout=admission_timeout,
        )

    return _run
