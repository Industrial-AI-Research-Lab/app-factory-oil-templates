import asyncio
import hashlib
import sys

import httpx
import pytest

from app.errors import ReportError
from app.render_workers import render_slots
from app.report_templates.admission import MAX_SOURCE_REQUESTS
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest


SOURCE = b"<p>123</p>"


def operation(kind):
    values = dict(source_url="https://uploads.test/source",
                  source_sha256=hashlib.sha256(SOURCE).hexdigest())
    if kind == "prepare":
        return prepare_template_impl, PrepareTemplateRequest(**values)
    return build_template_impl, BuildTemplateRequest(**values, template_name="small",
        template_upload_url="https://uploads.test/template",
        schema_upload_url="https://uploads.test/schema", tables=[],
        fields=[dict(element_id="t0001", original_value="123", field_name="number",
                     field_type="string", label="Number")])


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker resource limits")
@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prepare", "build"])
async def test_third_request_waits_before_get_then_succeeds(kind):
    calls, tasks = [], []
    downloaded = asyncio.Event()

    def respond(request):
        calls.append(request.method)
        if calls.count("GET") == MAX_SOURCE_REQUESTS:
            downloaded.set()
        return httpx.Response(200, content=SOURCE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        try:
            async with render_slots(), render_slots():
                for occupied in ("prepare", "build"):
                    invoke, request = operation(occupied)
                    tasks.append(asyncio.create_task(invoke(request, client, deadline_seconds=8)))
                await asyncio.wait_for(downloaded.wait(), 3)
                invoke, request = operation(kind)
                third = asyncio.create_task(invoke(request, client, deadline_seconds=8))
                tasks.append(third)
                await asyncio.sleep(.03)
                assert not third.done()
                assert calls == ["GET"] * MAX_SOURCE_REQUESTS
            results = await asyncio.wait_for(asyncio.gather(*tasks), 10)
            if kind == "prepare":
                assert results[-1]["elements"][0]["text"] == "123"
            else:
                assert results[-1].variables_count == 1
            assert calls.count("GET") == MAX_SOURCE_REQUESTS + 1
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prepare", "build"])
async def test_download_failure_releases_source_capacity(kind):
    calls = []

    def respond(request):
        calls.append(request.method)
        return httpx.Response(403)

    invoke, request = operation(kind)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        for _ in range(MAX_SOURCE_REQUESTS + 1):
            with pytest.raises(ReportError) as captured:
                await invoke(request, client)
            assert captured.value.code == "SOURCE_DOWNLOAD_FAILED"
    assert calls == ["GET"] * (MAX_SOURCE_REQUESTS + 1)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker resource limits")
@pytest.mark.asyncio
async def test_slow_download_expires_and_waiting_small_request_succeeds():
    ready = asyncio.Event()
    count = 0

    class SlowSource(httpx.AsyncByteStream):
        async def __aiter__(self):
            for byte in SOURCE:
                await asyncio.sleep(.1)
                yield bytes([byte])

    def respond(request):
        nonlocal count
        count += 1
        if count <= MAX_SOURCE_REQUESTS:
            if count == MAX_SOURCE_REQUESTS:
                ready.set()
            return httpx.Response(200, stream=SlowSource())
        return httpx.Response(200, content=SOURCE)

    tasks = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        try:
            for kind in ("prepare", "build"):
                invoke, request = operation(kind)
                tasks.append(asyncio.create_task(invoke(request, client, deadline_seconds=.25)))
            await asyncio.wait_for(ready.wait(), 2)
            invoke, request = operation("prepare")
            result = await asyncio.wait_for(invoke(request, client, deadline_seconds=5), 6)
            failures = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 2)
            assert all(isinstance(exc, ReportError) and exc.code == "SOURCE_TIMEOUT"
                       and exc.stage == "processing" and exc.details["retryable"]
                       for exc in failures)
            assert result["elements"][0]["text"] == "123"
            assert count == MAX_SOURCE_REQUESTS + 1
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker resource limits")
@pytest.mark.asyncio
async def test_build_releases_source_reservation_before_put():
    from app.report_templates.admission import source_admission

    put_started, release = asyncio.Event(), asyncio.Event()

    async def respond(request):
        if request.method == "PUT":
            put_started.set()
            await release.wait()
        return httpx.Response(200, content=SOURCE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async with source_admission(asyncio.get_running_loop().time() + 15):
            invoke, request = operation("build")
            task = asyncio.create_task(invoke(request, client, deadline_seconds=8))
            try:
                await asyncio.wait_for(put_started.wait(), 8)
                assert task.get_coro().cr_frame.f_locals["source"] is None
                invoke, request = operation("prepare")
                result = await asyncio.wait_for(invoke(request, client, deadline_seconds=5), 6)
                assert result["elements"][0]["text"] == "123"
                release.set()
                built = await asyncio.wait_for(task, 3)
                assert built.variables_count == 1
            finally:
                release.set()
                task.cancel()
                await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["prepare", "build"])
async def test_admission_timeout_is_temporary_and_does_not_start_get(kind):
    from app.report_templates.admission import source_admission

    calls = []

    def respond(request):
        calls.append(request.method)
        return httpx.Response(403)

    deadline = asyncio.get_running_loop().time() + 5
    invoke, request = operation(kind)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async with source_admission(deadline), source_admission(deadline):
            with pytest.raises(ReportError) as captured:
                await asyncio.wait_for(invoke(request, client, deadline_seconds=.02), 1)
            assert captured.value.code == "SOURCE_TIMEOUT"
            assert captured.value.stage == "processing"
            assert captured.value.details["retryable"] is True
            assert calls == []
        with pytest.raises(ReportError) as captured:
            await asyncio.wait_for(invoke(request, client, deadline_seconds=1), 2)
        assert captured.value.code == "SOURCE_DOWNLOAD_FAILED"
        assert calls == ["GET"]
