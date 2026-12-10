"""Regression checks for the tenant template process boundary."""
import asyncio
import sys

import pytest

from app.errors import ReportError
from app.report_templates.html_structure import FormDocument
from app.report_templates.isolation import run_worker


@pytest.mark.parametrize("source", [
    b"<p>&#123;&#123; 3*7 &#125;&#125;</p><p>123</p>",
    b'<p title="&#123;% for x in range(2) %}">123</p>',
    b"<p>&#x7b;# comment #}</p>",
])
def test_normalized_source_cannot_contain_jinja(source):
    with pytest.raises(ReportError) as error:
        FormDocument.parse(source)
    assert error.value.details["reason"] == "source_contains_jinja"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux resource limits")
@pytest.mark.asyncio
async def test_worker_preserves_validation_error(tmp_path):
    source, data, output = (tmp_path / name for name in ("source", "data", "out"))
    source.write_text("<p>{{ required }}</p>", encoding="utf-8")
    data.write_text("{}", encoding="utf-8")
    with pytest.raises(ReportError) as error:
        await run_worker(source, data, output, "html", asyncio.get_running_loop().time() + 10)
    assert error.value.code == "TEMPLATE_VARIABLE_MISSING"
    assert error.value.details["field"] == "required"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux resource limits")
@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_worker_is_reaped_on_timeout_or_cancellation(tmp_path, monkeypatch, cancel):
    source, data, output = (tmp_path / name for name in ("source", "data", "out"))
    source.write_text("<p>ok</p>", encoding="utf-8")
    data.write_text("{}", encoding="utf-8")
    created = asyncio.Event()
    processes = []
    spawn = asyncio.create_subprocess_exec

    async def finite_worker(*args, **kwargs):
        # A finite sleeper exercises cleanup without running an expensive template.
        process = await spawn(sys.executable, "-c", "import time; time.sleep(2)", **kwargs)
        processes.append(process)
        created.set()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", finite_worker)
    task = asyncio.create_task(run_worker(
        source, data, output, "html", asyncio.get_running_loop().time() + (10 if cancel else .2)
    ))
    await created.wait()
    if cancel:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        with pytest.raises(ReportError) as error:
            await task
        assert error.value.code == "RENDER_TIMEOUT"
    assert processes[0].returncode is not None
    assert not output.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux resource limits")
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["html", "prepare", "build"])
async def test_limits_are_installed_before_template_work(tmp_path, monkeypatch, mode):
    spawn = asyncio.create_subprocess_exec
    script = """
import resource
from pathlib import Path
from app.config import MAX_FORMAT_BYTES
from app.report_templates import worker
def check(source, data, output, fmt):
    assert resource.getrlimit(resource.RLIMIT_AS) == (512 * 1024 * 1024,) * 2
    assert 0 < resource.getrlimit(resource.RLIMIT_CPU)[0] < 1000
    assert resource.getrlimit(resource.RLIMIT_FSIZE) == (MAX_FORMAT_BYTES,) * 2
    Path(output).write_bytes(b'checked')
worker.run = check
worker.main()
"""

    async def instrumented_worker(*args, **kwargs):
        return await spawn(sys.executable, "-c", script, *args[-4:], **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", instrumented_worker)
    output = tmp_path / "output"
    await run_worker(tmp_path / "source", tmp_path / "data", output, mode,
                     asyncio.get_running_loop().time() + 10)
    assert output.read_bytes() == b"checked"
