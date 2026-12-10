import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.render_workers import render_slots
from app.report_templates.html_structure import FormDocument
from app.report_templates.isolation import run_worker
from app.report_templates.source import normalize_source


def prepare_preview(source, request):
    html_source, warnings, version = normalize_source(source, request.source_format)
    elements, tables = FormDocument.parse(html_source).preview()
    result = {
        "source_sha256": request.source_sha256,
        "source_format": request.source_format,
        "elements": elements,
        "tables": tables,
        "warnings": warnings,
    }
    if version:
        result["docling_version"] = version
    return result


async def prepare_in_worker(request, source, deadline):
    try:
        async with render_slots():
            with TemporaryDirectory() as directory:
                root = Path(directory)
                source_path, request_path = root / "source", root / "request.json"
                source_path.write_bytes(source)
                source = None
                request_path.write_text(request.model_dump_json(), encoding="utf-8")
                destination = root / "preview.json"
                await run_worker(source_path, request_path, destination, "prepare", deadline)
                return json.loads(destination.read_bytes())
    finally:
        source = None
