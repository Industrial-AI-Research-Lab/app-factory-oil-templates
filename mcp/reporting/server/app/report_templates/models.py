from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, Strict, model_validator

from app.models import FormatResult, OutputFilename, SafeRequestModel, Sha256, UploadUrl, upload_destination


class TemplateOutput(SafeRequestModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    format: Literal["html", "pdf", "docx", "xml"]
    filename: OutputFilename
    content_type: Literal["text/html", "application/pdf", "application/xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"]
    upload_url: UploadUrl

    @model_validator(mode="after")
    def correct_mime(self):
        if self.content_type != {"html": "text/html", "pdf": "application/pdf", "xml": "application/xml",
                                 "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[self.format]:
            raise ValueError("Incorrect output content type")
        return self


class RenderTemplatedRequest(SafeRequestModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    template_url: UploadUrl
    template_sha256: Annotated[Sha256, Strict()]
    schema_url: UploadUrl | None = None
    xsd_url: UploadUrl | None = None
    data: dict[str, Any]
    outputs: Annotated[list[TemplateOutput], Field(min_length=1, max_length=2)]
    manifest_upload_url: UploadUrl

    @model_validator(mode="after")
    def distinct_destinations(self):
        formats = [item.format for item in self.outputs]
        if len(formats) != len(set(formats)):
            raise ValueError("Duplicate output formats")
        if any(fmt in formats for fmt in ("docx", "xml")) and len(formats) != 1:
            raise ValueError("DOCX and XML each require their own template and render call")
        if self.xsd_url and formats != ["xml"]:
            raise ValueError("XSD requires XML output")
        sources = [self.template_url] + ([self.schema_url] if self.schema_url else [])
        sources += [self.xsd_url] if self.xsd_url else []
        paths = [upload_destination(url) for url in sources + [item.upload_url for item in self.outputs] + [self.manifest_upload_url]]
        if len(paths) != len(set(paths)):
            raise ValueError("Source and output destinations must be distinct")
        return self


class RenderTemplatedResponse(SafeRequestModel):
    model_config = ConfigDict(extra="forbid")
    template_sha256: Sha256
    formats: dict[Literal["html", "pdf", "docx", "xml"], FormatResult]
