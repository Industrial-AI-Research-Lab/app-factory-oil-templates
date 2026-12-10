
from pathlib import Path
from .config import E_DOWNLOAD_FAILED, E_URL_FORBIDDEN, E_URL_INVALID, PLANNING_MAX_DOWNLOAD_BYTES, PLANNING_MAX_REDIRECTS
from .errors import PlanningValidationError
from mcp_transport.isolated_process import run_isolated


def download_https(url, allowed, deadline):
    try:
        response = run_isolated(
            Path(__file__).with_name("https_worker.py"), {"url": url, "allowed": sorted(allowed), "limit": PLANNING_MAX_DOWNLOAD_BYTES,
                                "redirects": PLANNING_MAX_REDIRECTS}, deadline, PLANNING_MAX_DOWNLOAD_BYTES + 1,
        )
    except TimeoutError:
        raise PlanningValidationError(E_DOWNLOAD_FAILED, "download timed out") from None
    except Exception:
        raise PlanningValidationError(E_DOWNLOAD_FAILED, "download failed") from None
    if response[:1] == b"\x00":
        return response[1:]
    code = {b"\x05": E_URL_FORBIDDEN, b"\x06": E_URL_INVALID}.get(response[:1], E_DOWNLOAD_FAILED)
    raise PlanningValidationError(code, "HTTPS source refused")
