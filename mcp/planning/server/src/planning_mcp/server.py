"""Thin FastMCP transport wrapper for the Planning MCP.

The planning domain is exposed by the planning_adapter package. This module
owns only transport binding, request-boundary validation, and safe error
mapping. It does not import SAMPO, resource models, storage, graph, or
scheduling code.
"""

import argparse
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from datetime import date
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ValidationError

from planning_adapter import (
    ContractorSpec,
    ContractorSize,
    E_URL_INVALID,
    PlanningAlgorithm,
    PlanningObjective,
    ScheduleProjectRequest,
    ScheduleResult,
    # Inline path plus a stored copy (and `artifact`) when PLANNING_RESULT_BUCKET is configured.
    schedule_project_stored as _schedule_project,
    generate_contractor as _generate_contractor,
)

from mcp_transport import stateless_http_enabled
from planning_adapter.config import ERROR_CODES
from planning_mcp.boundary import build_request, run_bounded
from planning_mcp.file_tools import register_file_tool

logger = logging.getLogger(__name__)

__all__ = (
    "mcp",
    "main",
    "schedule_project",
    "generate_contractor",
)

HOST = "0.0.0.0"
try:
    PORT = int(os.environ.get("PORT", "8080"))
except ValueError:
    PORT = 8080
if not 1 <= PORT <= 65535:
    PORT = 8080
MCP_PATH = "/mcp"
SERVER_NAME = "planning"

_MCP_ALLOWED_HOSTS_ENV = "MCP_ALLOWED_HOSTS"
_MCP_ALLOWED_ORIGINS_ENV = "MCP_ALLOWED_ORIGINS"

_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def _published_port() -> int | None:
    """Host port published by compose (MCP_PUBLISHED_PORT), if any; host clients send it in the Host header."""
    raw = os.environ.get("MCP_PUBLISHED_PORT", "").strip()
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 65535 else None


_DEFAULT_PORTS = tuple(dict.fromkeys(port for port in (PORT, _published_port()) if port))
_DEFAULT_ALLOWED_HOSTS = tuple(
    dict.fromkeys(
        [f"{host}:{port}" for port in _DEFAULT_PORTS for host in _LOOPBACK_HOSTS]
        + (list(_LOOPBACK_HOSTS) if PORT in (80, 443) else [])
    )
)
_DEFAULT_ALLOWED_ORIGINS = tuple(
    f"{scheme}://{host}" for scheme in ("http", "https") for host in _DEFAULT_ALLOWED_HOSTS
)


def _normalize_host(value: str) -> str:
    """Validate and canonicalize one exact Host authority; wildcards are forbidden."""
    if not value or value != value.strip() or "*" in value:
        raise ValueError("MCP allow-list entries must be exact hosts")
    try:
        parts = urlsplit(f"//{value}")
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError("invalid MCP Host allow-list entry") from None
    if not hostname or parts.username or parts.password or parts.path or parts.query or parts.fragment:
        raise ValueError("invalid MCP Host allow-list entry")
    normalized = f"[{hostname.lower()}]" if ":" in hostname else hostname.lower()
    if port is not None:
        normalized += f":{port}"
    if normalized != value.lower():
        raise ValueError("MCP Host allow-list entries must use canonical host:port syntax")
    return normalized


def _normalize_origin(value: str) -> str:
    """Validate one exact HTTP(S) origin without path, credentials, or wildcard."""
    if not value or value != value.strip() or "*" in value:
        raise ValueError("MCP allow-list entries must be exact origins")
    try:
        parts = urlsplit(value)
        scheme = parts.scheme.lower()
        authority = _normalize_host(parts.netloc)
    except ValueError:
        raise ValueError("invalid MCP Origin allow-list entry") from None
    if scheme not in {"http", "https"} or not parts.netloc or parts.path or parts.query or parts.fragment:
        raise ValueError("invalid MCP Origin allow-list entry")
    normalized = f"{scheme}://{authority}"
    if normalized != value.lower():
        raise ValueError("MCP Origin allow-list entries must use canonical origin syntax")
    return normalized


def _allow_list(
    raw: str | None,
    default: tuple[str, ...],
    *,
    normalize,
) -> list[str]:
    if raw is None or not raw.strip():
        return [*default]
    entries = [part.strip() for part in raw.split(",")]
    if any(not part for part in entries):
        raise ValueError("MCP allow-list contains an empty entry")
    normalized = [normalize(part) for part in entries]
    return [*dict.fromkeys(normalized)]


def build_transport_security() -> TransportSecuritySettings:
    """Explicit loopback-only DNS rebinding protection (host is 0.0.0.0)."""
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_allow_list(
            os.environ.get(_MCP_ALLOWED_HOSTS_ENV), _DEFAULT_ALLOWED_HOSTS, normalize=_normalize_host
        ),
        allowed_origins=_allow_list(
            os.environ.get(_MCP_ALLOWED_ORIGINS_ENV), _DEFAULT_ALLOWED_ORIGINS, normalize=_normalize_origin
        ),
    )


mcp = FastMCP(
    SERVER_NAME,
    host=HOST,
    port=PORT,
    stateless_http=stateless_http_enabled(),
    transport_security=build_transport_security(),
)


def _bounded_env_int(name: str, default: int, maximum: int) -> int:
    try:
        return max(1, min(int(os.environ.get(name, str(default))), maximum))
    except ValueError:
        return default


_MAX_CONCURRENT = _bounded_env_int("PLANNING_MAX_CONCURRENT", 2, 16)
_DEADLINE_SECONDS = _bounded_env_int("PLANNING_DEADLINE_SECONDS", 300, 3600)
_ADMISSION = BoundedSemaphore(_MAX_CONCURRENT)
_EXECUTOR = ThreadPoolExecutor(max_workers=_MAX_CONCURRENT, thread_name_prefix="planning")


SCHEDULE_PROJECT_DESCRIPTION = (
    "Schedule an oil&gas field development project via the planning adapter. Intended only for construction scheduling of "
    "oil&gas field development; nothing else. csv_url is the s3:// URI of the planning table (planning_artifact.uri of "
    "map_project_graph) or an allow-listed https:// URL. "
    "Errors are exactly one of these codes: " + ", ".join(ERROR_CODES) + ". "
    "E_RESULT_STORE_UNAVAILABLE (schedule not written) is an infrastructure failure: retry once with IDENTICAL "
    "arguments after a backoff. E_NORM_MISSING (the catalog has no norm for a work) and "
    "E_RESULT_TOO_LARGE are never retried."
    " FS, SS and FF use integer day lags with whole-work durations for heft, heft_between, topological and"
    " randomized_topological. One pair of works may have several links of different types. Genetic supports FS with lag >= 0 and SS with lag 0;"
    " other temporal links fail E_EDGE_INVALID."
    " Crews and durations come from the normative catalog of the deployment; its path is never an argument."
    " Outside genetic, crew bounds are fixed to the"
    " catalog variant with the smallest total crew; genetic explores fitting variants. Automatic contractor pools"
    " also use minimum crews. The smallest crew does not necessarily have the longest duration."
)


@mcp.tool(name="schedule_project", description=SCHEDULE_PROJECT_DESCRIPTION)
async def schedule_project(
    csv_url: str,
    algorithm: PlanningAlgorithm,
    optimization_objective: PlanningObjective,
    genetic_generations: int | None = None,
    deadline: date | None = None,
    contractors: list[ContractorSpec] | None = None,
    project_start_date: date | None = None,
    contractor_size: ContractorSize = "mid",
) -> ScheduleResult:
    """Schedule an oil&gas field development project via the planning adapter.

    Intended only for construction scheduling of oil&gas field development;
    nothing else.
    """
    request = build_request(
        csv_url=csv_url,
        algorithm=algorithm,
        optimization_objective=optimization_objective,
        genetic_generations=genetic_generations,
        deadline=deadline,
        contractors=contractors,
        project_start_date=project_start_date,
        contractor_size=contractor_size,
    )
    logger.info(
        "[PLANNING_MCP][TOOL] tool=schedule_project algorithm=%s objective=%s -- start",
        request.algorithm,
        request.optimization_objective,
    )
    result = await run_bounded(
        _EXECUTOR,
        _ADMISSION,
        _DEADLINE_SECONDS,
        _schedule_project,
        request,
        tool="schedule_project",
        pass_should_abort=True,
    )
    logger.info("[PLANNING_MCP][TOOL] tool=schedule_project -- finished")
    return result


@mcp.tool(name="generate_contractor")
async def generate_contractor(csv_url: str, contractor_size: ContractorSize = "mid") -> ContractorSpec:
    """Propose an editable SAMPO AVG contractor for the same oil&gas project."""
    try:
        ScheduleProjectRequest(csv_url=csv_url, algorithm="heft", optimization_objective="min_time")
    except ValidationError:
        raise ValueError(E_URL_INVALID) from None
    return await run_bounded(
        _EXECUTOR,
        _ADMISSION,
        _DEADLINE_SECONDS,
        _generate_contractor,
        csv_url,
        contractor_size,
        tool="generate_contractor",
    )


register_file_tool(mcp, executor=_EXECUTOR, admission=_ADMISSION, deadline_seconds=_DEADLINE_SECONDS)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="planning_mcp")
    parser.add_argument(
        "--transport",
        default="streamable-http",
        choices=("streamable-http",),
        help="MCP transport (AppFactory mode: streamable-http)",
    )
    parser.parse_args(argv)
    logger.info(
        "[PLANNING_MCP][SERVE] host=%s port=%d path=%s -- starting",
        HOST,
        PORT,
        MCP_PATH,
    )
    mcp.run(transport="streamable-http")
