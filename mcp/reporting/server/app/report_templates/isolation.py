"""Run tenant template work under the shared render budget."""
import asyncio
import json
import logging
import sys

from app.config import MAX_FORMAT_BYTES
from app.errors import ReportError
from app.render_workers import finish_process_cleanup, stop_process, wait_for_process

logger = logging.getLogger(__name__)


async def run_worker(source, data, destination, mode, deadline):
    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise ReportError("RENDER_TIMEOUT", "render", {})
    spawning = asyncio.create_task(asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.report_templates.worker",
        str(source), str(data), str(destination), mode,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    ))
    try:
        process = await asyncio.shield(spawning)
    except asyncio.CancelledError:
        process = await finish_process_cleanup(spawning)
        await finish_process_cleanup(asyncio.create_task(stop_process(process)))
        logger.warning("[REPORT_TEMPLATE] mode=%s worker_pid=%s — cancelled during startup",
                       mode, process.pid)
        raise
    logger.info("[REPORT_TEMPLATE] mode=%s worker_pid=%s — started", mode, process.pid)
    try:
        rc = await wait_for_process(
            process, max(0, deadline - asyncio.get_running_loop().time())
        )
    except TimeoutError:
        logger.warning("[REPORT_TEMPLATE] mode=%s — worker deadline exceeded", mode)
        raise ReportError("RENDER_TIMEOUT", "render", {}) from None
    finally:
        logger.info("[REPORT_TEMPLATE] mode=%s worker_pid=%s returncode=%s — stopped",
                    mode, process.pid, process.returncode)
    error_path = destination.with_suffix(".error.json")
    if rc != 0:
        logger.warning("[REPORT_TEMPLATE] mode=%s returncode=%s — worker failed", mode, rc)
        if error_path.is_file() and error_path.stat().st_size <= 16384:
            error = json.loads(error_path.read_bytes())
            raise ReportError(error["code"], error["stage"], error["details"])
        raise ReportError("RENDER_FAILED", "render", {})
    if not destination.is_file():
        raise ReportError("RENDER_FAILED", "render", {})
    limit = 1024 * 1024 if mode == "prepare" else MAX_FORMAT_BYTES
    if destination.stat().st_size > limit:
        raise ReportError("OUTPUT_TOO_LARGE", "render", {})
