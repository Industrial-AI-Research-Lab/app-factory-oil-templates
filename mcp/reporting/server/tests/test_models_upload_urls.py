import json

import pytest
from models_support import request_data, single_output_request_data
from pydantic import TypeAdapter, ValidationError

from app.config import upload_allowed_origins
from app.models import RenderReportRequest

INVALID_ORIGIN = "REPORTING_UPLOAD_ALLOWED_ORIGINS contains an invalid origin"


def request_with_upload_url(upload_url, location="output"):
    data = single_output_request_data()
    if location == "output":
        data["outputs"][0]["upload_url"] = upload_url
    else:
        data["manifest_upload_url"] = upload_url
    return data


@pytest.mark.parametrize(
    ("location", "unsafe_url"),
    [
        ("output", "https://attacker.test/report?signature=stolen"),
        ("manifest", "http://uploads.test/manifest?signature=stolen"),
    ],
)
def test_upload_destinations_require_an_allowed_https_origin(location, unsafe_url):
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(
            request_with_upload_url(unsafe_url, location)
        )


def test_upload_destinations_allow_opted_in_plain_http_object_storage(monkeypatch):
    monkeypatch.setenv("ALLOW_INSECURE_OBJECT_STORAGE", "true")
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", "http://minio:9000")
    data = single_output_request_data()
    data["outputs"][0]["upload_url"] = "http://minio:9000/report.pdf?signature=pdf"
    data["manifest_upload_url"] = (
        "http://minio:9000/export-manifest.json?signature=manifest"
    )

    accepted = RenderReportRequest.model_validate(data)

    assert accepted.outputs[0].upload_url.scheme == "http"
    assert accepted.manifest_upload_url.scheme == "http"


def test_plain_http_object_storage_remains_disabled_without_opt_in(monkeypatch):
    monkeypatch.delenv("ALLOW_INSECURE_OBJECT_STORAGE", raising=False)
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", "http://minio:9000")
    data = single_output_request_data()
    data["outputs"][0]["upload_url"] = "http://minio:9000/report.pdf"
    data["manifest_upload_url"] = "http://minio:9000/export-manifest.json"

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


@pytest.mark.parametrize("location", ["output", "manifest"])
def test_upload_destinations_reject_userinfo(location):
    data = request_with_upload_url(
        "https://user:secret@uploads.test/report?signature=signed", location
    )

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(data)


def test_upload_destinations_fail_closed_without_configured_origins(monkeypatch):
    monkeypatch.delenv("REPORTING_UPLOAD_ALLOWED_ORIGINS")

    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(single_output_request_data())


@pytest.mark.parametrize(
    "origin",
    [
        "https://uploads.test:not-a-port",
        "https://uploads.test.",
        "https://uploads.test/bucket",
        "https://uploads.test?x=1",
        "https://*.uploads.test",
        "https://uploads.test:0",
        "https://user:secret@uploads.test",
        "https://uploads .test",
        "ftp://uploads.test",
        "uploads.test",
    ],
)
def test_malformed_configured_origin_raises_stable_configuration_error(
    monkeypatch, origin
):
    monkeypatch.setenv("REPORTING_UPLOAD_ALLOWED_ORIGINS", origin)

    with pytest.raises(RuntimeError, match=INVALID_ORIGIN):
        upload_allowed_origins()


def test_configured_origins_normalise_case_default_port_and_unicode_hosts(
    monkeypatch,
):
    monkeypatch.setenv(
        "REPORTING_UPLOAD_ALLOWED_ORIGINS",
        " https://Uploads.TEST:443 ,https://münchen.test,, https://[::1]:9000/ ",
    )

    assert upload_allowed_origins() == frozenset(
        {"https://uploads.test", "https://xn--mnchen-3ya.test", "https://[::1]:9000"}
    )


@pytest.mark.parametrize(
    "upload_url",
    [
        "https://Uploads.TEST:443/report?signature=pdf",
        "https://münchen.test/report?signature=pdf",
        "https://xn--mnchen-3ya.test/report?signature=pdf",
        "https://[::1]:9000/report?signature=pdf",
    ],
)
def test_upload_url_matches_a_configured_origin_by_normalised_key(
    monkeypatch, upload_url
):
    monkeypatch.setenv(
        "REPORTING_UPLOAD_ALLOWED_ORIGINS",
        "https://uploads.test,https://münchen.test,https://[::1]:9000",
    )

    accepted = RenderReportRequest.model_validate(request_with_upload_url(upload_url))

    assert accepted.outputs[0].upload_url.host in {
        "uploads.test",
        "xn--mnchen-3ya.test",
        "[::1]",
    }


@pytest.mark.parametrize(
    "upload_url",
    [
        "https://uploads.test./report?signature=pdf",
        "https://uploads.test:8443/report?signature=pdf",
        "https://uploads.test.attacker.test/report?signature=pdf",
    ],
)
def test_upload_url_outside_the_configured_origin_is_rejected(upload_url):
    with pytest.raises(ValidationError):
        RenderReportRequest.model_validate(request_with_upload_url(upload_url))


def test_validation_error_text_hides_signed_urls():
    data = request_data()
    data["outputs"] = [data["outputs"][0]]
    data["outputs"][0]["content_type"] = "text/plain"

    with pytest.raises(ValidationError) as captured:
        RenderReportRequest.model_validate(data)

    assert "signature=pdf" not in str(captured.value)
    assert "signature=manifest" not in str(captured.value)
    structured = json.dumps(captured.value.errors(), default=str)
    assert "signature=pdf" not in structured
    assert "signature=manifest" not in structured
    assert "signature=" not in captured.value.json()


@pytest.mark.parametrize("entrypoint", ["constructor", "json", "type_adapter"])
def test_all_validation_entrypoints_hide_signed_urls(entrypoint):
    data = single_output_request_data()
    data["outputs"][0]["content_type"] = "text/plain"

    with pytest.raises(ValidationError) as captured:
        if entrypoint == "constructor":
            RenderReportRequest(**data)
        elif entrypoint == "json":
            RenderReportRequest.model_validate_json(json.dumps(data))
        else:
            TypeAdapter(RenderReportRequest).validate_python(data)

    structured = json.dumps(captured.value.errors(), default=str)
    assert "signature=" not in str(captured.value)
    assert "signature=" not in structured
    assert "signature=" not in captured.value.json()
