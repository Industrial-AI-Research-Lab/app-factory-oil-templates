import io
import re
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED

from app.report_templates.html_structure import fail
from app.report_templates.xml_safety import parse_xml


WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": WORD}
MAX_DOCX_BYTES = 16 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024


def read_docx(source, max_bytes=MAX_DOCX_BYTES):
    if len(source) > max_bytes:
        fail("docx_source_too_large")
    try:
        with ZipFile(io.BytesIO(source)) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(entries) > 2048 or len(names) != len(set(names)):
                fail("docx_archive_invalid")
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(names):
                fail("docx_archive_invalid")
            if sum(entry.file_size for entry in entries) > MAX_UNPACKED_BYTES:
                fail("docx_expanded_too_large")
            for entry in entries:
                if (entry.flag_bits & 1 or entry.filename.startswith("/")
                        or ".." in entry.filename.split("/") or "\\" in entry.filename
                        or ":" in entry.filename or "vbaProject" in entry.filename):
                    fail("docx_archive_invalid")
            parts = {entry.filename: archive.read(entry) for entry in entries}
    except (BadZipFile, RuntimeError, OSError, ValueError) as exc:
        from app.errors import ReportError
        if isinstance(exc, ReportError):
            raise
        fail("docx_archive_invalid")
    for name, payload in parts.items():
        if name.endswith((".xml", ".rels")):
            root = parse_xml(payload, "TEMPLATE_INVALID")
            if name == "word/document.xml" and (root.tag != f"{{{WORD}}}document" or root.find("w:body", NS) is None):
                fail("docx_body_missing")
            if name.endswith(".rels") and root.xpath("//*[@TargetMode='External']"):
                fail("docx_external_relationship")
    return parts


def word_parts(parts):
    return ["word/document.xml"] + sorted(
        name for name in parts if re.fullmatch(r"word/(header|footer)\d+\.xml", name)
    )


def write_docx(parts):
    target = io.BytesIO()
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name, payload in sorted(parts.items()):
            item = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            archive.writestr(item, payload)
    return target.getvalue()
