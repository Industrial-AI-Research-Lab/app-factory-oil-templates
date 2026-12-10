"""Upload validated templates, reporting partial storage state explicitly."""
import base64
import hashlib

from app.errors import ReportError
from app.uploads import UploadError, put_bytes

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


async def upload_templates(request, template, schema, built, client):
    mime = "application/xml" if request.target == "xml" else "text/plain"
    files = [("template", request.template_upload_url, template, mime),
             ("schema", request.schema_upload_url, schema, "application/json")]
    docx_hash = None
    if request.docx_template_upload_url:
        payload = base64.b64decode(built["docx"], validate=True)
        docx_hash = hashlib.sha256(payload).hexdigest()
        files.append(("docx_template", request.docx_template_upload_url, payload, DOCX_MIME))
    uploaded = []
    for name, url, payload, mime in files:
        try:
            await put_bytes(url, payload, mime, client)
        except UploadError as exc:
            raise ReportError(exc.code, "upload", {"file": name, "uploaded": uploaded}) from None
        uploaded.append(name)
    return docx_hash
