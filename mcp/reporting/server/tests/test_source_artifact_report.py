import hashlib
import json

import httpx
import pytest
from app.models import RenderReportRequest
from app.report_tool import render_report_impl
from test_report_tool import request_fixture


def query_document(value=7, sha="a" * 64):
    return {
        "columns": ["value", "source_id", "fragment_id"],
        "rows": [{"value": value, "source_id": "doc-1", "fragment_id": "b" * 64}],
        "source_refs": [{"source_id": "doc-1", "fragment_id": "b" * 64}],
        "sql": "SELECT value, source_id, fragment_id FROM observations",
        "parameters": [],
        "truncated": False,
        "collection_sha256": sha,
    }


def artifact_request(document):
    payload = json.dumps(document).encode()
    data = request_fixture().model_dump(mode="json")
    data["template_version"] = "1.2.0"
    data["outputs"] = [
        {
            "format": "json",
            "filename": "report.json",
            "content_type": "application/json",
            "upload_url": "https://uploads.test/report",
        }
    ]
    data["source_artifacts"] = [
        {
            "url": "https://uploads.test/source",
            "expected_sha256": hashlib.sha256(payload).hexdigest(),
        }
    ]
    data["expected_collection_sha256"] = document["collection_sha256"]
    data["report_data"]["answer"] = "A fabricated narrative"
    return data, payload


@pytest.mark.asyncio
async def test_report_uses_downloaded_query_values_instead_of_copied_cells():
    data, payload = artifact_request(query_document())
    uploads = {}

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, content=payload)
        uploads[request.url.path] = json.loads(request.content)
        return httpx.Response(200)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        response = await render_report_impl(
            RenderReportRequest.model_validate(data), client
        )
    result = uploads["/report"]
    assert result["tables"][0]["rows"][0]["values"]["value"] == 7
    assert "fabricated" not in result["answer"]
    assert result["sources"][0]["source_id"] == "doc-1"
    assert [s.sha256 for s in response.source_artifacts] == [
        hashlib.sha256(payload).hexdigest()
    ]
    assert response.collection_sha256 == "a" * 64


@pytest.mark.asyncio
async def test_changed_source_bytes_never_upload_a_report():
    from app.errors import ReportError

    data, payload = artifact_request(query_document())
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, content=payload + b" ")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ReportError) as caught:
            await render_report_impl(RenderReportRequest.model_validate(data), client)
    assert caught.value.code == "SOURCE_CHECKSUM_MISMATCH"
    assert [r.method for r in requests] == ["GET"]


@pytest.mark.asyncio
async def test_other_collection_source_never_uploads_a_report():
    from app.errors import ReportError

    data, payload = artifact_request(query_document())
    data["expected_collection_sha256"] = "c" * 64
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, content=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ReportError) as caught:
            await render_report_impl(RenderReportRequest.model_validate(data), client)
    assert caught.value.code == "SOURCE_INVALID"
    assert [r.method for r in requests] == ["GET"]


@pytest.mark.asyncio
async def test_source_redirect_is_not_followed():
    from app.errors import ReportError

    data, _ = artifact_request(query_document())
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://outside.test/private"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ReportError) as caught:
            await render_report_impl(RenderReportRequest.model_validate(data), client)
    assert caught.value.code == "SOURCE_DOWNLOAD_FAILED"
    assert [r.url.host for r in requests] == ["uploads.test"]


def test_report_cannot_overwrite_a_source_artifact():
    from pydantic import ValidationError

    data, _ = artifact_request(query_document())
    data["outputs"][0]["upload_url"] = data["source_artifacts"][0]["url"]
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)
