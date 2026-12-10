from lxml import etree

from app.errors import ReportError
from app.report_templates.xml_safety import compile_xsd
from app.report_templates.xml_templates import add_loop, serialize_template


XS = "{http://www.w3.org/2001/XMLSchema}"


def invalid(path, reason):
    raise ReportError("XML_SCHEMA_INVALID", "validate", {"path": path, "reason": reason})


class XsdTemplate:
    def __init__(self, schema, xsd, mapping):
        self.xsd, _ = compile_xsd(xsd)
        self.fields, self.mapping = schema["fields"], mapping
        self.namespace = self.xsd.get("targetNamespace")
        self.qualified = self.xsd.get("elementFormDefault") == "qualified"
        self.loops, self.used, self.visited = [], set(), 0
        for node in self.xsd.iter():
            if any(mark in value for value in node.attrib.values() for mark in ("{{", "{%", "{#")):
                invalid("/", "jinja_in_xsd")
        allowed = set(self.fields)
        for name, field in self.fields.items():
            if field["type"] == "table":
                allowed.update(name + "." + key for key in field["columns"])
        if set(mapping) - allowed or any(not isinstance(path, str) or not path.startswith("/") for path in mapping.values()):
            invalid("/", "invalid_xml_mapping")
        if len(set(mapping.values())) != len(mapping):
            invalid("/", "duplicate_xml_mapping")

    def definition(self, node):
        reference = node.get("ref")
        if reference:
            name = reference.split(":")[-1]
            matches = [item for item in self.xsd.findall(XS + "element") if item.get("name") == name]
            if len(matches) != 1:
                invalid("/", "unresolved_element_reference")
            return matches[0]
        return node

    def field(self, path, local, table):
        for key, target in self.mapping.items():
            if target == path:
                if "." in key and key.split(".", 1)[0] != table:
                    invalid(path, "column_outside_its_table")
                return key
        if table and local in self.fields[table]["columns"] and table + "." + local not in self.mapping:
            return table + "." + local
        if not table and local in self.fields and local not in self.mapping:
            return local
        return None

    def complex_type(self, node):
        inline = node.find(XS + "complexType")
        if inline is not None:
            return inline
        type_name = node.get("type", "")
        prefix, _, local = type_name.rpartition(":")
        if prefix and node.nsmap.get(prefix) == XS[1:-1]:
            return None
        matches = [item for item in self.xsd.findall(XS + "complexType") if item.get("name") == (local or type_name)]
        return matches[0] if matches else None

    def emit(self, declaration, parent, path="", table=None, depth=0):
        self.visited += 1
        if depth > 32 or self.visited > 1000:
            invalid(path, "xsd_structure_too_large")
        node = self.definition(declaration)
        name = node.get("name")
        if not name:
            invalid(path, "unnamed_element")
        path += "/" + name
        if declaration.get("maxOccurs") == "0":
            return None
        key = self.field(path, name, table)
        many = (declaration.get("maxOccurs", "1") not in ("0", "1")
                or key in self.fields and self.fields[key]["type"] == "table")
        loop_index = None
        if many:
            if table or key not in self.fields or self.fields[key]["type"] != "table":
                invalid(path, "repeated_element_requires_table_mapping")
            if parent is None:
                invalid(path, "repeated_root")
            loop_index = add_loop(parent, key, self.loops)
            table = key
            self.used.add(key)
        qualified = parent is None or declaration.get("ref") or declaration.get("form", "qualified" if self.qualified else "unqualified") == "qualified"
        tag = f"{{{self.namespace}}}{name}" if self.namespace and qualified else name
        element = etree.Element(tag, nsmap={"ns": self.namespace} if self.namespace and parent is None else None)
        if parent is not None:
            parent.append(element)
        complex_type = self.complex_type(node)
        if complex_type is None:
            constant = node.get("fixed", node.get("default"))
            if key:
                if key in self.fields and self.fields[key]["type"] == "table":
                    invalid(path, "table_requires_complex_element")
                element.text = "{{ " + ("row['" + key.split(".", 1)[1] + "']" if "." in key else key) + " }}"
                self.used.add(key)
            elif constant is not None:
                element.text = constant
            elif declaration.get("minOccurs", "1") == "0" and parent is not None:
                parent.remove(element)
            else:
                invalid(path, "missing_field_mapping")
        else:
            for child in complex_type:
                if child.tag == XS + "sequence":
                    if child.get("maxOccurs", "1") != "1":
                        invalid(path, "repeating_sequence_unsupported")
                    for entry in child:
                        if entry.tag != XS + "element":
                            invalid(path, "unsupported_xsd_particle")
                        self.emit(entry, element, path, table, depth + 1)
                elif child.tag == XS + "attribute":
                    attribute = child.get("name")
                    if not attribute or child.get("form", self.xsd.get("attributeFormDefault", "unqualified")) != "unqualified":
                        invalid(path, "unsupported_xsd_attribute")
                    field = self.field(path + "/@" + attribute, attribute, table)
                    if field:
                        if field in self.fields and self.fields[field]["type"] == "table":
                            invalid(path + "/@" + attribute, "attribute_requires_scalar")
                        element.set(attribute, "{{ " + ("row['" + field.split(".", 1)[1] + "']" if "." in field else field) + " }}")
                        self.used.add(field)
                    elif child.get("fixed", child.get("default")) is not None:
                        element.set(attribute, child.get("fixed", child.get("default")))
                    elif child.get("use") == "required":
                        invalid(path + "/@" + attribute, "missing_field_mapping")
                elif child.tag != XS + "annotation":
                    invalid(path, "unsupported_xsd_structure")
        if loop_index is not None:
            parent.append(etree.Comment(f"REPORT_LOOP_CLOSE_{loop_index}"))
        return element


def build_from_xsd(schema, xsd, mapping, root_name):
    compiler = XsdTemplate(schema, xsd, mapping)
    roots = compiler.xsd.findall(XS + "element")
    if root_name:
        roots = [node for node in roots if node.get("name") == root_name]
    if len(roots) != 1:
        invalid("/", "select_xml_root")
    root = compiler.emit(roots[0], None)
    if set(mapping) - compiler.used:
        invalid("/", "unused_xml_mapping")
    return serialize_template(root, compiler.loops)
