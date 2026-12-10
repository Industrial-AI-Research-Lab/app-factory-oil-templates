from lxml import etree

from app.errors import ReportError


def parse_xml(source, code="XML_INVALID"):
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                                 huge_tree=False, recover=False)
        root = etree.fromstring(source, parser)
        if root.getroottree().docinfo.doctype or root.xpath("//processing-instruction()"):
            raise ValueError("DTD and processing instructions are forbidden")
        return root
    except (etree.XMLSyntaxError, ValueError, TypeError) as exc:
        raise ReportError(code, "validate", {"reason": "unsafe_or_invalid_xml"}) from exc


def compile_xsd(source):
    try:
        root = parse_xml(source, "XML_SCHEMA_INVALID")
    except ReportError as exc:
        exc.details["path"] = "/"
        raise
    if root.tag != "{http://www.w3.org/2001/XMLSchema}schema":
        raise ReportError("XML_SCHEMA_INVALID", "validate", {"path": "/"})
    if root.xpath(".//@schemaLocation") or root.xpath(
        ".//xs:include | .//xs:import | .//xs:redefine",
        namespaces={"xs": "http://www.w3.org/2001/XMLSchema"},
    ):
        raise ReportError("XML_SCHEMA_INVALID", "validate", {"reason": "external_schema_forbidden", "path": "/"})
    try:
        return root, etree.XMLSchema(root)
    except etree.XMLSchemaParseError as exc:
        raise ReportError("XML_SCHEMA_INVALID", "validate", {"path": "/"}) from exc


def validate_xml(source, xsd=None):
    root = parse_xml(source)
    if xsd is not None:
        _, validator = compile_xsd(xsd)
        if not validator.validate(root):
            error = validator.error_log.last_error
            raise ReportError("XML_SCHEMA_INVALID", "validate", {
                "path": (error.path if error is not None else None) or "/",
            })
    return root
