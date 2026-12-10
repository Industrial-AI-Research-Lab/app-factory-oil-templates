"""Isolated worker: output is untrusted and can be resource expensive."""
import json
import sys
from pathlib import Path

import re

from app.config import MAX_FORMAT_BYTES, RENDER_DEADLINE_SECONDS
from app.errors import ReportError


def forbid_fetch(url, *args, **kwargs):
    if re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+", url, re.IGNORECASE):
        from weasyprint import default_url_fetcher
        return default_url_fetcher(url, *args, **kwargs)
    raise ValueError("External and local resources are disabled")


def main():
    template_path, data_path, output_path, fmt = sys.argv[1:]
    # Linux container workers must fail closed if limits cannot be installed.
    import resource
    import math

    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (math.ceil(RENDER_DEADLINE_SECONDS),) * 2)
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FORMAT_BYTES,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        run(template_path, data_path, output_path, fmt)
    except ReportError as exc:
        Path(output_path).with_suffix(".error.json").write_text(
            json.dumps({"code": exc.code, "stage": exc.stage, "details": exc.details}),
            encoding="utf-8",
        )
        raise SystemExit(1) from None


def run(template_path, data_path, output_path, fmt):
    if fmt == "prepare":
        from app.report_templates.builder_models import PrepareTemplateRequest
        from app.report_templates.preparation import prepare_preview

        request = PrepareTemplateRequest.model_validate_json(Path(data_path).read_bytes())
        result = prepare_preview(Path(template_path).read_bytes(), request)
        Path(output_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return
    if fmt == "build":
        from app.report_templates.build_outputs import compile_outputs
        from app.report_templates.builder_models import BuildTemplateRequest

        request = BuildTemplateRequest.model_validate_json(Path(data_path).read_bytes())
        xsd_path = Path(data_path).with_suffix(".xsd")
        result = compile_outputs(Path(template_path).read_bytes(), request,
                                 xsd_path.read_bytes() if xsd_path.exists() else None)
        Path(output_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return
    if fmt in ("docx", "xml"):
        source = Path(template_path).read_bytes()
        data = json.loads(Path(data_path).read_bytes())
        if fmt == "docx":
            from app.report_templates.docx_templates import render_docx
            render_docx(source, data, Path(output_path))
        else:
            from app.report_templates.xml_templates import render_xml
            xsd_path = Path(data_path).with_suffix(".xsd")
            rendered = render_xml(source, data, xsd_path.read_bytes() if xsd_path.exists() else None)
            Path(output_path).write_bytes(rendered)
        return
    from app.report_templates.validation import render_html

    rendered = render_html(Path(template_path).read_text(encoding="utf-8"), json.loads(Path(data_path).read_text(encoding="utf-8")))
    if fmt == "html":
        Path(output_path).write_bytes(rendered.encode("utf-8"))
    elif fmt == "pdf":
        # Import the native PDF engine only for PDF output. HTML needs no Pango/GTK.
        from weasyprint import HTML
        HTML(string=rendered, url_fetcher=forbid_fetch).write_pdf(output_path)
    else:
        raise ValueError("Unsupported format")


if __name__ == "__main__":
    main()
