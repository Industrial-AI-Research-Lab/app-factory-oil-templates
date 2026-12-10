import asyncio
import hashlib
import os
import signal
import sys
from pathlib import Path

import httpx
import pytest

from app.errors import ReportError
from app.render_workers import render_slots
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.preparation import prepare_preview
from app.report_templates.render_tool import render_templated_impl


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux worker resource limits")
URL = "https://uploads.test/source"
HTML = b"<p>123</p>"


def request_for(source=HTML, source_format="html"):
    return PrepareTemplateRequest(source_url=URL,
        source_sha256=hashlib.sha256(source).hexdigest(), source_format=source_format)


def client_for(source, calls):
    def respond(request):
        calls.append(request.method)
        return httpx.Response(200, content=source)
    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


@pytest.mark.asyncio
@pytest.mark.parametrize("source_format", ["html", "docling_json"])
async def test_preview_contract_is_preserved_in_another_process(monkeypatch, source_format):
    source = HTML if source_format == "html" else (
        Path(__file__).parent / "fixtures" / "docling_report.json").read_bytes()
    request = request_for(source, source_format)
    processes, calls = [], []
    spawn = asyncio.create_subprocess_exec

    async def record_process(*args, **kwargs):
        assert args[-1] == "prepare"
        process = await spawn(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", record_process)
    async with client_for(source, calls) as client:
        result = await prepare_template_impl(request, client)
    assert result == prepare_preview(source, request)
    assert calls == ["GET"]
    assert len(processes) == 1
    assert processes[0].pid != os.getpid()
    assert processes[0].returncode == 0


def operation_request(operation):
    request = request_for().model_dump()
    if operation == "prepare":
        return PrepareTemplateRequest(**request), prepare_template_impl
    if operation == "build":
        return BuildTemplateRequest(**request, template_name="small",
            template_upload_url="https://uploads.test/template",
            schema_upload_url="https://uploads.test/schema",
            fields=[dict(element_id="t0001", original_value="123", field_name="number",
                         field_type="string", label="Number")], tables=[]), build_template_impl
    return RenderTemplatedRequest(template_url=URL, template_sha256=request["source_sha256"],
        data={}, outputs=[dict(format="html", filename="report.html", content_type="text/html",
                               upload_url="https://uploads.test/report")],
        manifest_upload_url="https://uploads.test/manifest"), render_templated_impl


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["prepare", "build", "render"])
async def test_waiting_for_shared_slot_uses_deadline_without_starting_worker(monkeypatch, operation):
    processes, calls = [], []
    spawn = asyncio.create_subprocess_exec

    async def record_process(*args, **kwargs):
        processes.append(args[-1])
        return await spawn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", record_process)
    request, invoke = operation_request(operation)
    async with client_for(HTML, calls) as client:
        async with render_slots(), render_slots():
            with pytest.raises(ReportError) as captured:
                await invoke(request, client, deadline_seconds=.02)
            assert render_slots().locked()
            assert processes == []
        result = await prepare_template_impl(request_for(), client)
    assert captured.value.code == ("RENDER_TIMEOUT" if operation == "render" else "SOURCE_TIMEOUT")
    assert result["elements"][0]["text"] == "123"
    assert calls == ["GET", "GET"]
    assert processes == ["prepare"]


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_take_or_release_occupied_slot():
    downloaded = asyncio.Event()
    calls = []

    def respond(request):
        calls.append(request.method)
        downloaded.set()
        return httpx.Response(200, content=HTML)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async with render_slots(), render_slots():
            task = asyncio.create_task(prepare_template_impl(request_for(), client))
            await downloaded.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert render_slots().locked()
        result = await prepare_template_impl(request_for(), client)
    assert result["elements"][0]["text"] == "123"
    assert calls == ["GET", "GET"]


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_running_preparation_is_reaped_and_slot_released(monkeypatch, cancel):
    spawned, calls, ready = [], [], asyncio.Event()
    spawn = asyncio.create_subprocess_exec

    async def finite_worker(*args, **kwargs):
        if not spawned:
            process = await spawn(sys.executable, "-c", "import time; time.sleep(10)", **kwargs)
            spawned.append(process)
            ready.set()
            return process
        return await spawn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", finite_worker)
    async with client_for(HTML, calls) as client:
        task = asyncio.create_task(prepare_template_impl(
            request_for(), client, deadline_seconds=10 if cancel else .5))
        await asyncio.wait_for(ready.wait(), 5)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(ReportError) as captured:
                await task
            assert captured.value.code == "SOURCE_TIMEOUT"
        assert spawned[0].returncode is not None
        result = await prepare_template_impl(request_for(), client)
    assert result["elements"][0]["text"] == "123"
    assert calls == ["GET", "GET"]


@pytest.mark.asyncio
async def test_cancellation_during_subprocess_creation_reaps_child(monkeypatch):
    spawn = asyncio.create_subprocess_exec
    ready, release = asyncio.Event(), asyncio.Event()
    processes, calls = [], []

    async def delayed_spawn(*args, **kwargs):
        process = await spawn(sys.executable, "-c", "import time; time.sleep(10)", **kwargs)
        processes.append(process)
        ready.set()
        await release.wait()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)
    async with client_for(HTML, calls) as client:
        task = asyncio.create_task(prepare_template_impl(request_for(), client))
        await asyncio.wait_for(ready.wait(), 5)
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert processes[0].returncode is not None
    assert not render_slots().locked()
    assert calls == ["GET"]


@pytest.mark.asyncio
async def test_repeated_cancellation_still_kills_unresponsive_worker(tmp_path, monkeypatch):
    marker = tmp_path / "ready"
    spawn = asyncio.create_subprocess_exec
    processes, calls = [], []
    script = (
        "import signal,time; from pathlib import Path; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"Path({str(marker)!r}).write_text('ready'); time.sleep(10)"
    )

    async def unresponsive_worker(*args, **kwargs):
        process = await spawn(sys.executable, "-c", script, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unresponsive_worker)
    async with client_for(HTML, calls) as client:
        task = asyncio.create_task(prepare_template_impl(request_for(), client))
        async with asyncio.timeout(5):
            while not marker.exists():
                await asyncio.sleep(.01)
        task.cancel()
        await asyncio.sleep(.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 5)
        assert processes[0].returncode == -signal.SIGKILL
        assert not render_slots().locked()
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        result = await prepare_template_impl(request_for(), client)
    assert result["elements"][0]["text"] == "123"
    assert calls == ["GET", "GET"]
