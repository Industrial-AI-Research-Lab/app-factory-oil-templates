import hashlib
import json
from io import BytesIO

import httpx
import pytest
from docx import Document
from fastmcp import Client

from app.errors import ReportError
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import BuildTemplateRequest, PrepareTemplateRequest
from app.report_templates.models import RenderTemplatedRequest
from app.report_templates.render_tool import render_templated_impl
from app.report_templates.template_uploads import DOCX_MIME
from app.server import mcp
from docx_template_support import ORIGIN, blank_docx, docx_build_request
from xml_template_support import MAPPING, SCHEMA, XSD


def store_client(objects, uploads):
    def handler(request):
        path = request.url.path
        if request.method == "GET":
            return httpx.Response(200, content=objects[path]) if path in objects else httpx.Response(404)
        if request.method == "PUT":
            if path.endswith(".docx.j2"):
                assert request.headers["content-type"] == DOCX_MIME
            if path == "/template":
                assert request.headers["content-type"] == "application/xml"
            uploads[path] = request.content
            objects[path] = request.content
            return httpx.Response(200)
        return httpx.Response(405)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def render_request(template, fmt, mime, data, **extra):
    return RenderTemplatedRequest.model_validate(dict(
        template_url=ORIGIN + "/template", template_sha256=hashlib.sha256(template).hexdigest(),
        data=data, outputs=[dict(format=fmt, filename="filled." + fmt,
                                content_type=mime, upload_url=ORIGIN + "/filled")],
        manifest_upload_url=ORIGIN + "/manifest", **extra,
    ))


@pytest.mark.asyncio
async def test_docx_full_prepare_build_render_pipeline():
    source = blank_docx()
    request = docx_build_request(source)
    objects, uploads = {"/blank.docx": source}, {}
    async with store_client(objects, uploads) as client:
        preview = await prepare_template_impl(PrepareTemplateRequest(
            source_url=request.source_url, source_sha256=request.source_sha256, source_format="docx",
        ), client)
        assert uploads == {}
        assert any(item["text"] == "Report 001" for item in preview["elements"])
        result = await build_template_impl(request, client)
        assert set(uploads) == {"/corporate.html.j2", "/corporate.docx.j2", "/corporate.schema.json"}
        template = uploads["/corporate.docx.j2"]
        assert result.docx_template_sha256 == hashlib.sha256(template).hexdigest()
        objects["/template"] = template
        rendered = await render_templated_impl(render_request(template, "docx", DOCX_MIME, {
            "number": "77", "works": [{"name": "Completed", "amount": 99}],
        }), client)
    assert rendered.formats["docx"].status == "ready"
    document = Document(BytesIO(uploads["/filled"]))
    assert document.paragraphs[0].text == "Report 77"
    assert document.tables[0].cell(1, 0).text == "Completed"
    manifest = json.loads(uploads["/manifest"])
    assert manifest["formats"]["docx"]["sha256"] == hashlib.sha256(uploads["/filled"]).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_xsd", [False, True])
async def test_xml_build_from_existing_schema_then_render(with_xsd):
    source = json.dumps(SCHEMA).encode()
    request = BuildTemplateRequest(
        source_url=ORIGIN + "/schema", source_sha256=hashlib.sha256(source).hexdigest(),
        source_format="schema_json", target="xml", template_name="exchange", fields=[], tables=[],
        template_upload_url=ORIGIN + "/template", schema_upload_url=ORIGIN + "/copy.schema.json",
        xsd_url=ORIGIN + "/xsd" if with_xsd else None, xml_mapping=MAPPING if with_xsd else {},
    )
    uploads = {}
    async with store_client({"/schema": source, "/xsd": XSD}, uploads) as client:
        result = await build_template_impl(request, client)
        template = uploads["/template"]
        assert result.template_sha256 == hashlib.sha256(template).hexdigest()
        rendered = await render_templated_impl(render_request(template, "xml", "application/xml", {
            "number": '<&"', "works": [{"name": "Check", "amount": 42}],
        }, xsd_url=ORIGIN + "/xsd" if with_xsd else None), client)
    assert rendered.formats["xml"].status == "ready"
    assert b"&lt;&amp;" in uploads["/filled"]
    assert json.loads(uploads["/manifest"])["formats"]["xml"]["content_type"] == "application/xml"


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt,body,data,code", [
    ("xml", b'<report>{{ missing }}</report>', {}, "TEMPLATE_VARIABLE_MISSING"),
    ("xml", b'<!DOCTYPE report><report/>', {}, "XML_INVALID"),
    ("xml", b'<Report><Number>1</Number><Work><Description>x</Description><Price>bad</Price></Work></Report>', {}, "XML_SCHEMA_INVALID"),
    ("docx", b'not a DOCX package', {}, "TEMPLATE_INVALID"),
])
async def test_format_failures_happen_before_any_put(fmt, body, data, code):
    uploads = {}
    request = render_request(body, fmt, DOCX_MIME if fmt == "docx" else "application/xml", data,
                             xsd_url=ORIGIN + "/xsd" if code == "XML_SCHEMA_INVALID" else None)
    async with store_client({"/template": body, "/xsd": XSD}, uploads) as client:
        with pytest.raises(ReportError) as captured:
            await render_templated_impl(request, client)
    assert captured.value.code == code
    assert uploads == {}
    if code == "XML_SCHEMA_INVALID":
        assert captured.value.details["path"].endswith("/Price")


@pytest.mark.asyncio
async def test_mcp_discovery_exposes_docx_xml_contracts():
    async with Client(mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    assert len(tools) == 4
    prepare = tools["prepare_report_template"].inputSchema["properties"]
    assert "docx" in prepare["source_format"]["enum"]
    build = tools["build_report_template"].inputSchema["properties"]
    assert "schema_json" in build["source_format"]["enum"]
    assert build["target"]["enum"] == ["html", "xml"]
    assert "docx_template_upload_url" in build and "xsd_url" in build
    render = tools["render_templated_report"].inputSchema["properties"]
    assert set(render["outputs"]["items"]["properties"]["format"]["enum"]) == {"html", "pdf", "docx", "xml"}
    assert "xsd_url" in render
