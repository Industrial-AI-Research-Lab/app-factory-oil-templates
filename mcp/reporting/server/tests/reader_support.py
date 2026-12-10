import hashlib
import io
import json
from pathlib import Path

import httpx
import pytest
from app.config import RENDER_DEADLINE_SECONDS
from app.models import RenderReportRequest
from app.report_tool import render_report_impl
from pypdf import PdfReader

FIXTURES = Path(__file__).parent / "fixtures"
KNOWLEDGE = FIXTURES / "knowledge-reader"
COLLECTION = "8c52e29ca936d4410469eae32ce713446712501842f964fddbad0dd1d3e99cd5"
CONTENT_TYPES = {
    "txt": "text/plain",
    "json": "application/json",
    "csv": "text/csv",
    "html": "text/html",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
ENVELOPE = {
    "project_id": "report-demo",
    "run_id": "run-001",
    "result_id": "reader-result",
    "result_version": "1",
    "title": "Проверочный отчёт",
}


def _weasyprint_loads():
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


requires_weasyprint = pytest.mark.skipif(
    not _weasyprint_loads(), reason="WeasyPrint cannot load its native libraries"
)


def fixture_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


FACET_FIXTURES = {
    "observations": "observations.json",
    "coverage": "coverage.json",
    "schema_counts": "schema-counts.json",
}


def knowledge_sources(roles=("ontology", "fact_graph"), ontology="ontology.json"):
    sources = [
        (None, fixture_json(KNOWLEDGE / "query-1.json")),
        (None, fixture_json(KNOWLEDGE / "query-2.json")),
    ]
    if "ontology" in roles:
        sources.append(("ontology", fixture_json(KNOWLEDGE / ontology)))
    if "fact_graph" in roles:
        sources.append(("fact_graph", fixture_json(KNOWLEDGE / "fact-graph.json")))
    for role, name in FACET_FIXTURES.items():
        if role in roles:
            sources.append((role, fixture_json(KNOWLEDGE / name)))
    return sources


def news_sources(name="news-result-nasa.json"):
    return [(None, fixture_json(FIXTURES / name))]


def response_sources(sources):
    return [
        {
            "expected_sha256": hashlib.sha256(
                json.dumps(document, ensure_ascii=False).encode()
            ).hexdigest()
        }
        for _, document in sources
    ]


async def render_sources(
    template_id,
    version,
    sources,
    formats=("json",),
    envelope=None,
    render_deadline_seconds=RENDER_DEADLINE_SECONDS,
):
    payloads = {}
    artifacts = []
    for index, (role, document) in enumerate(sources):
        payload = json.dumps(document, ensure_ascii=False).encode()
        path = f"/source-{index}"
        payloads[path] = payload
        artifact = {
            "url": f"https://uploads.test{path}",
            "expected_sha256": hashlib.sha256(payload).hexdigest(),
        }
        if role is not None:
            artifact["role"] = role
        artifacts.append(artifact)
    data = {
        "report_data": {**ENVELOPE, **(envelope or {})},
        "template_id": template_id,
        "template_version": version,
        "outputs": [
            {
                "format": fmt,
                "filename": f"report.{fmt}",
                "content_type": CONTENT_TYPES[fmt],
                "upload_url": f"https://uploads.test/report.{fmt}",
            }
            for fmt in formats
        ],
        "manifest_upload_url": "https://uploads.test/manifest",
        "source_artifacts": artifacts,
    }
    if template_id == "knowledge":
        data["expected_collection_sha256"] = COLLECTION
    uploads = {}

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, content=payloads[request.url.path])
        uploads[request.url.path] = request.content
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        response = await render_report_impl(
            RenderReportRequest.model_validate(data),
            client,
            render_deadline_seconds=render_deadline_seconds,
        )
    return response, uploads


def sources_1_4():
    return [
        (None, fixture_json(KNOWLEDGE / "query-1.json")),
        (None, fixture_json(KNOWLEDGE / "query-2.json")),
        ("ontology", fixture_json(KNOWLEDGE / "ontology-1.4.json")),
        ("fact_graph", fixture_json(KNOWLEDGE / "fact-graph.json")),
        ("observations", fixture_json(KNOWLEDGE / "observations.json")),
        ("coverage", fixture_json(KNOWLEDGE / "coverage.json")),
        ("schema_counts", fixture_json(KNOWLEDGE / "schema-counts.json")),
    ]


def calculator_sources():
    return sources_1_4() + [
        ("calculator", fixture_json(KNOWLEDGE / "calculator-capillary.json"))
    ]


def without(*roles):
    return [s for s in sources_1_4() if s[0] not in roles]


def replaced(role, document):
    return without(role) + [(role, document)]


async def html_1_4(sources=None):
    _, uploads = await render_sources(
        "knowledge",
        "1.4.0",
        sources or sources_1_4(),
        ("html",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    return uploads["/report.html"].decode("utf-8")


async def pdf_1_4(sources=None):
    _, uploads = await render_sources(
        "knowledge",
        "1.4.0",
        sources or sources_1_4(),
        ("pdf",),
        envelope={"answers": fixture_json(KNOWLEDGE / "answers.json")},
    )
    reader = PdfReader(io.BytesIO(uploads["/report.pdf"]))
    text = " ".join(page.extract_text() for page in reader.pages)
    return " ".join(text.split()), len(reader.pages)
