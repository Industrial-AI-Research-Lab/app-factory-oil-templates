"""MCP entrypoints for tenant templates; the generic report tool stays independent."""
import asyncio
from typing import Annotated, Any, Literal

import httpx
from fastmcp.exceptions import ToolError
from pydantic import ValidationError, WithJsonSchema

from app.config import TOOL_TIMEOUT_SECONDS, UPLOAD_DEADLINE_SECONDS
from app.errors import ReportError
from app.models import UPLOAD_URL_JSON_SCHEMA
from app.report_templates.builder import build_template_impl, prepare_template_impl
from app.report_templates.builder_models import (
    BuildTemplateRequest, BuildTemplateResponse, FieldReplacement,
    PrepareTemplateRequest, TableReplacement,
)
from app.report_templates.models import RenderTemplatedRequest, RenderTemplatedResponse, TemplateOutput
from app.report_templates.render_tool import render_templated_impl

UPLOAD_TIMEOUT = httpx.Timeout(UPLOAD_DEADLINE_SECONDS, connect=5.0)
UploadUrlInput = Annotated[str, WithJsonSchema(UPLOAD_URL_JSON_SCHEMA)]
TemplateOutputTargetsInput = Annotated[list[dict[str, Any]], WithJsonSchema({
    "type": "array", "minItems": 1, "maxItems": 2, "items": TemplateOutput.model_json_schema(),
})]

FieldReplacementsInput = Annotated[
    list[dict[str, Any]],
    WithJsonSchema({"type": "array", "maxItems": 200, "items": FieldReplacement.model_json_schema()}),
]
TableReplacementsInput = Annotated[
    list[dict[str, Any]],
    WithJsonSchema({"type": "array", "maxItems": 40, "items": TableReplacement.model_json_schema()}),
]


def register_template_tools(mcp):
    @mcp.tool(
        name="render_templated_report",
        description="Render a tenant-supplied sandboxed Jinja template to HTML/PDF, DOCX or XML and upload outputs.",
        output_schema=RenderTemplatedResponse.model_json_schema(),
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    async def render_templated_report_tool(
        template_url: UploadUrlInput,
        template_sha256: str,
        data: dict[str, Any],
        outputs: TemplateOutputTargetsInput,
        manifest_upload_url: UploadUrlInput,
        schema_url: UploadUrlInput | None = None,
        xsd_url: UploadUrlInput | None = None,
    ) -> dict[str, Any]:
        try:
            request = await asyncio.to_thread(
                RenderTemplatedRequest.model_validate,
                dict(template_url=template_url, template_sha256=template_sha256,
                     data=data, outputs=outputs, manifest_upload_url=manifest_upload_url,
                     schema_url=schema_url, xsd_url=xsd_url),
            )
            async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT) as client:
                result = await render_templated_impl(request, client)
        except ValidationError:
            raise ToolError("INVALID_INPUT:validate") from None
        except ReportError as exc:
            # Include the variable or XSD path so the caller can correct its data.
            field = (exc.details.get("field") or exc.details.get("path")) if isinstance(exc.details, dict) else None
            suffix = f":{field}" if field else ""
            raise ToolError(f"{exc.code}:{exc.stage}{suffix}") from None
        return result.model_dump(mode="json")


    @mcp.tool(
        name="prepare_report_template",
        description=(
            "Inspect an HTML, DOCX or DoclingDocument JSON form without LLM; return stable "
            "text element IDs and table/row IDs. Agent selects replacements using these IDs. "
            "No files are uploaded."
        ),
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    async def prepare_report_template_tool(
        source_url: UploadUrlInput,
        source_sha256: str,
        source_format: Literal["html", "docling_json", "docx"] = "html",
    ) -> dict[str, Any]:
        try:
            request = PrepareTemplateRequest.model_validate(
                {"source_url": source_url, "source_sha256": source_sha256, "source_format": source_format}
            )
            async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT) as client:
                result = await prepare_template_impl(request, client)
        except ValidationError:
            raise ToolError("INVALID_INPUT:validate") from None
        except ReportError as exc:
            reason = (exc.details.get("path") or exc.details.get("reason")) if isinstance(exc.details, dict) else None
            raise ToolError(f"{exc.code}:{exc.stage}" + (f":{reason}" if reason else "")) from None
        return result

    @mcp.tool(
        name="build_report_template",
        description=(
            "Deterministically build a sandboxed Jinja .html.j2 template and .schema.json "
            "from HTML, Docling JSON or DOCX using element/row IDs. DOCX requires docx_template_upload_url for .docx.j2. "
            "target=xml builds .xml.j2; schema_json input requires fields=[], tables=[]. Optional XSD defines XML structure. Independent presigned PUT URLs required."
        ),
        output_schema=BuildTemplateResponse.model_json_schema(),
        timeout=TOOL_TIMEOUT_SECONDS,
    )
    async def build_report_template_tool(
        source_url: UploadUrlInput,
        source_sha256: str,
        template_name: str,
        fields: FieldReplacementsInput,
        tables: TableReplacementsInput,
        template_upload_url: UploadUrlInput,
        schema_upload_url: UploadUrlInput,
        source_format: Literal["html", "docling_json", "docx", "schema_json"] = "html",
        target: Literal["html", "xml"] = "html",
        docx_template_upload_url: UploadUrlInput | None = None,
        xsd_url: UploadUrlInput | None = None,
        xml_mapping: dict[str, str] | None = None,
        xml_root: str | None = None,
    ) -> dict[str, Any]:
        try:
            request = BuildTemplateRequest.model_validate({
                "source_url": source_url,
                "source_sha256": source_sha256,
                "source_format": source_format,
                "template_name": template_name,
                "fields": fields,
                "tables": tables,
                "template_upload_url": template_upload_url,
                "schema_upload_url": schema_upload_url,
                "target": target,
                "docx_template_upload_url": docx_template_upload_url,
                "xsd_url": xsd_url,
                "xml_mapping": xml_mapping or {},
                "xml_root": xml_root,
            })
            async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT) as client:
                result = await build_template_impl(request, client)
        except ValidationError:
            raise ToolError("INVALID_INPUT:validate") from None
        except ReportError as exc:
            reason = (exc.details.get("path") or exc.details.get("reason")) if isinstance(exc.details, dict) else None
            file = exc.details.get("file") if isinstance(exc.details, dict) else None
            suffix = f":{reason}" if reason else (f":{file}" if file else "")
            raise ToolError(f"{exc.code}:{exc.stage}{suffix}") from None
        return result.model_dump(mode="json", by_alias=True, exclude_none=True)
