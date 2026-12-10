import hashlib
import json
from pathlib import Path

import httpx
import pytest
from app.models import RenderReportRequest
from app.report_tool import render_report_impl
from test_report_tool import request_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [False, True])
async def test_news_export_uses_canonical_counts_and_dates(empty):
    document = json.loads(
        (Path(__file__).parent / "fixtures/news-result.json").read_text()
    )
    if empty:
        document["publications"] = []
        document["events"] = []
        document["statistics"] = {
            "publication_count": 0,
            "event_count": 0,
            "categories": {},
        }
    payload = json.dumps(document).encode()
    data = request_fixture().model_dump(mode="json")
    data["template_id"] = "news"
    data["template_version"] = "1.0.0"
    data["report_data"] = {
        k: data["report_data"][k]
        for k in ("project_id", "run_id", "result_id", "result_version", "title")
    }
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
            "url": "https://uploads.test/news",
            "expected_sha256": hashlib.sha256(payload).hexdigest(),
        }
    ]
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
    report = uploads["/report"]
    assert response.formats["json"].status == "ready"
    assert report["metadata"]["publication_count"] == (0 if empty else 2)
    assert report["metadata"]["event_count"] == (0 if empty else 1)
    assert len(report["sources"]) == (0 if empty else 2)
    if not empty:
        assert (
            report["sources"][0]["published_date"]
            == document["publications"][0]["published_date"]
        )
        assert (
            report["sources"][0]["date_basis"]
            == document["publications"][0]["date_basis"]
        )
        assert (
            report["tables"][1]["rows"][0]["values"]["description"]
            == document["events"][0]["description"]
        )
