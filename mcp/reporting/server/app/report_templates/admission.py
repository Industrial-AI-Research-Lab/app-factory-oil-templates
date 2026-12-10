import asyncio
import logging
import weakref
from contextlib import asynccontextmanager

from app.errors import ReportError


MAX_SOURCE_REQUESTS = 2
_slots_by_loop = weakref.WeakKeyDictionary()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def source_admission(deadline):
    loop = asyncio.get_running_loop()
    slots = _slots_by_loop.get(loop)
    if slots is None:
        slots = asyncio.BoundedSemaphore(MAX_SOURCE_REQUESTS)
        _slots_by_loop[loop] = slots
    try:
        async with asyncio.timeout_at(deadline):
            async with slots:
                if loop.time() >= deadline:
                    raise TimeoutError
                yield
    except TimeoutError:
        logger.warning("[REPORT_TEMPLATE] source processing deadline exceeded")
        raise ReportError("SOURCE_TIMEOUT", "processing", {"retryable": True}) from None
    except ReportError as exc:
        if exc.code != "RENDER_TIMEOUT":
            raise
        raise ReportError("SOURCE_TIMEOUT", "processing", {"retryable": True}) from None
