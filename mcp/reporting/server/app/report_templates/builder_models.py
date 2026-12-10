"""Contract for deterministic document template preparation and construction."""
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, Strict, StringConstraints, model_validator

from app.models import SafeRequestModel, Sha256, UploadUrl, upload_destination

TemplateName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
FieldName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
XmlRoot = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")]


class FieldReplacement(SafeRequestModel):
    model_config = ConfigDict(extra="forbid")
    element_id: str
    original_value: Annotated[str, Field(min_length=1, max_length=3000)]
    field_name: FieldName
    field_type: Literal["string", "number", "date"]
    label: Annotated[str, Field(min_length=1, max_length=200)]
    example: str | float | int | None = None


class ColumnRule(SafeRequestModel):
    model_config = ConfigDict(extra="forbid")
    field_name: FieldName
    field_type: Literal["string", "number", "date"]
    label: Annotated[str, Field(min_length=1, max_length=200)]


class TableReplacement(SafeRequestModel):
    model_config = ConfigDict(extra="forbid")
    table_id: str
    row_ids: Annotated[list[str], Field(min_length=1, max_length=100)]
    field_name: FieldName
    label: Annotated[str, Field(min_length=1, max_length=200)]
    columns: Annotated[dict[str, ColumnRule], Field(min_length=1, max_length=40)]


class PrepareTemplateRequest(SafeRequestModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    source_url: UploadUrl
    source_sha256: Annotated[Sha256, Strict()]
    source_format: Literal["html", "docling_json", "docx", "schema_json"] = "html"


class BuildTemplateRequest(PrepareTemplateRequest):
    template_name: TemplateName
    fields: Annotated[list[FieldReplacement], Field(max_length=200)]
    tables: Annotated[list[TableReplacement], Field(max_length=40)]
    template_upload_url: UploadUrl
    schema_upload_url: UploadUrl
    target: Literal["html", "xml"] = "html"
    docx_template_upload_url: UploadUrl | None = None
    xsd_url: UploadUrl | None = None
    xml_mapping: dict[str, str] = Field(default_factory=dict, max_length=240)
    xml_root: XmlRoot | None = None

    @model_validator(mode="after")
    def distinct_locations(self):
        destinations = [
            upload_destination(self.source_url),
            upload_destination(self.template_upload_url),
            upload_destination(self.schema_upload_url),
        ]
        destinations += [upload_destination(url) for url in (self.docx_template_upload_url, self.xsd_url) if url]
        if len(set(destinations)) != len(destinations):
            raise ValueError("Source, template and schema must be distinct objects")
        if self.source_format == "schema_json":
            if self.target != "xml" or self.fields or self.tables:
                raise ValueError("Existing schema requires XML target without replacements")
        elif not self.fields and not self.tables:
            raise ValueError("At least one replacement is required")
        if self.source_format == "docx" and self.target == "html" and not self.docx_template_upload_url:
            raise ValueError("DOCX source requires a DOCX template upload URL")
        if self.docx_template_upload_url and (self.source_format != "docx" or self.target != "html"):
            raise ValueError("DOCX templates require a DOCX source and HTML target")
        if self.target != "xml" and (self.xsd_url or self.xml_mapping or self.xml_root):
            raise ValueError("XML settings require an XML target")
        return self


class BuildTemplateResponse(SafeRequestModel):
    model_config = ConfigDict(extra="forbid")
    template_id: str
    template_sha256: Sha256
    schema_sha256: Sha256
    schema_data: dict[str, Any] = Field(alias="schema")
    variables_count: int
    warnings: list[str]
    docx_template_sha256: Sha256 | None = None
