import json
from pathlib import Path

from app.models import RenderReportRequest


def fixture(name="small.json"):
    return json.loads((Path(__file__).parent / "fixtures" / name).read_text())


def request_data():
    return {
        "report_data": fixture(),
        "template_id": "knowledge",
        "template_version": "1.0.0",
        "outputs": [
            {
                "format": "pdf",
                "filename": "Отчёт.pdf",
                "content_type": "application/pdf",
                "upload_url": "https://uploads.test/pdf?signature=secret-pdf",
            }
        ],
        "manifest_upload_url": (
            "https://uploads.test/manifest?signature=secret-manifest"
        ),
    }


def request_fixture():
    return RenderReportRequest.model_validate(request_data())
