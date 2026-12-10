import os
from urllib.parse import urlsplit


SERVICE_ID = "reporting-mcp"
TEMPLATE_IDS = ("news", "knowledge", "corporate")
REPORT_KIND_HEADINGS = {
    "economics": "Технико-экономический отчёт",
    "technology": "Технологический отчёт",
    "environment": "Экологический отчёт",
    "technical": "Техническое описание",
    "project": "Проектная ведомость",
}
TEMPLATE_VERSIONS = {
    "corporate": ("1.0.0",),
    "news": ("1.0.0", "1.1.0", "1.2.0", "1.3.0"),
    "knowledge": ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"),
}
READER_VERSIONS = {"news": ("1.2.0",), "knowledge": ("1.3.0", "1.4.0")}
BROAD_VERSIONS = {"news": "1.3.0"}
FACET_VERSIONS = {"knowledge": ("1.4.0",)}
FACET_ROLES = ("observations", "coverage", "schema_counts")
CALCULATOR_ROLE = "calculator"
MAX_CALCULATORS = 4


def is_reader(template_id, template_version):
    return template_version in READER_VERSIONS.get(template_id, ())


def reader_variant(template_id, template_version):
    if template_version == BROAD_VERSIONS.get(template_id):
        return "broad"
    if is_reader(template_id, template_version):
        return "reader"
    return None


def has_facets(template_id, template_version):
    return template_version in FACET_VERSIONS.get(template_id, ())


def has_calculators(template_id, template_version):
    return has_facets(template_id, template_version)


MAX_REPORT_DATA_BYTES = 10 * 1024 * 1024
MAX_REQUEST_BODY_BYTES = 12 * 1024 * 1024
MAX_OUTPUTS = 8
MAX_SOURCE_ARTIFACTS = 20
MAX_FORMAT_BYTES = 64 * 1024 * 1024
MAX_TOTAL_OUTPUT_BYTES = 192 * 1024 * 1024
MAX_CONCURRENT_RENDERS = 2
RENDER_DEADLINE_SECONDS = 180.0
UPLOAD_DEADLINE_SECONDS = 30.0
TOOL_TIMEOUT_SECONDS = (
    RENDER_DEADLINE_SECONDS + (MAX_OUTPUTS + 1) * UPLOAD_DEADLINE_SECONDS + 10.0
)
DEFAULT_GRAPH_MAX_NODES = 500
DEFAULT_GRAPH_MAX_EDGES = 2000
DEFAULT_PORTS = {"http": 80, "https": 443}
INVALID_UPLOAD_ORIGIN = "REPORTING_UPLOAD_ALLOWED_ORIGINS contains an invalid origin"


def allow_insecure_object_storage():
    return (
        os.environ.get("ALLOW_INSECURE_OBJECT_STORAGE", "false").strip().casefold()
        == "true"
    )


def scheme_is_allowed(scheme):
    return scheme == "https" or (scheme == "http" and allow_insecure_object_storage())


def graph_limits():
    values = []
    for name, default in (
        ("REPORT_GRAPH_MAX_NODES", DEFAULT_GRAPH_MAX_NODES),
        ("REPORT_GRAPH_MAX_EDGES", DEFAULT_GRAPH_MAX_EDGES),
    ):
        try:
            value = int(os.environ.get(name, default))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("graph limits must be positive integers") from exc
        if value <= 0:
            raise RuntimeError("graph limits must be positive integers")
        values.append(value)
    return tuple(values)


def origin_key(scheme, hostname, port):
    # The same key as Domain MCP's and the Docling adapter's origin check, so
    # one OIL_MCP_OBJECT_STORAGE_ALLOWED_ORIGINS value means one thing to all
    # three services; the hostname arrives bare, without IPv6 brackets.
    host = hostname.encode("idna").decode("ascii").casefold()
    if ":" in host:
        host = f"[{host}]"
    suffix = "" if port in (None, DEFAULT_PORTS.get(scheme)) else f":{port}"
    return f"{scheme}://{host}{suffix}"


def upload_allowed_origins():
    origins = set()
    for value in os.environ.get("REPORTING_UPLOAD_ALLOWED_ORIGINS", "").split(","):
        value = value.strip()
        if not value:
            continue
        try:
            parsed = urlsplit(value)
            port = parsed.port
            hostname = parsed.hostname or ""
            origin = origin_key(parsed.scheme, hostname, port)
        except (UnicodeError, ValueError) as exc:
            raise RuntimeError(INVALID_UPLOAD_ORIGIN) from exc
        if (
            any(character.isspace() or ord(character) < 32 for character in value)
            or not scheme_is_allowed(parsed.scheme)
            or not hostname
            or hostname.endswith(".")
            or "*" in hostname
            or port == 0
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise RuntimeError(INVALID_UPLOAD_ORIGIN)
        origins.add(origin)
    return frozenset(origins)
