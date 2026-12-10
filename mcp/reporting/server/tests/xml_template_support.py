SCHEMA = {"schema_version": "1.0", "template_name": "report", "fields": {
    "number": {"type": "string", "example": "001"},
    "works": {"type": "table", "columns": {
        "name": {"type": "string"}, "amount": {"type": "number"},
    }, "example": [{"name": "Inspection", "amount": 100}]},
}}
XSD = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
<xs:element name="Report"><xs:complexType><xs:sequence>
<xs:element name="Number" type="xs:string"/>
<xs:element name="Work" minOccurs="0" maxOccurs="unbounded"><xs:complexType>
<xs:sequence><xs:element name="Description" type="xs:string"/>
<xs:element name="Price" type="xs:decimal"/></xs:sequence>
<xs:attribute name="code" type="xs:string"/>
</xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element>
</xs:schema>'''
MAPPING = {"number": "/Report/Number", "works": "/Report/Work",
           "works.name": "/Report/Work/Description", "works.amount": "/Report/Work/Price"}
