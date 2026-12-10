import unittest


def package():
    return {
        "id": "pressure",
        "version": "1.0.0",
        "title": "Pressure",
        "description": "Constant-density hydrostatics",
        "assumptions": ["Constant density"],
        "sources": {
            "calculation.py": "def calculate(inputs, context):\n    return {'pressure': inputs['rho'] * 9.80665}\n"
        },
        "methods": [
            {
                "name": "calculate",
                "description": "Pressure for a one metre column",
                "handler": "calculation:calculate",
                "input_schema": {
                    "type": "object",
                    "properties": {"rho": {"type": "number"}},
                    "required": ["rho"],
                    "additionalProperties": False,
                },
                "output_schema": {
                    "type": "object",
                    "properties": {"pressure": {"type": "number"}},
                    "required": ["pressure"],
                },
                "example": {"rho": 1000},
            }
        ],
    }


class ContractTests(unittest.TestCase):
    def test_rejects_banned_keywords_only_in_active_schema_positions(self):
        from calculator_builder.contract import check_schema

        containers = {
            **{
                key: lambda child: {"field": child}
                for key in ("properties", "$defs", "dependentSchemas")
            },
            **{
                key: lambda child: [child]
                for key in ("allOf", "anyOf", "oneOf", "prefixItems")
            },
            **{
                key: lambda child: child
                for key in (
                    "additionalProperties",
                    "unevaluatedProperties",
                    "propertyNames",
                    "items",
                    "contains",
                    "unevaluatedItems",
                    "not",
                    "if",
                    "then",
                    "else",
                    "contentSchema",
                )
            },
        }
        for position, wrap in containers.items():
            for child in (
                {"$ref": "#"},
                {"$dynamicRef": "#"},
                {"$recursiveRef": "#"},
                {"pattern": "x"},
                {"patternProperties": {"x": {}}},
            ):
                with self.subTest(position=position, child=child), self.assertRaises(
                    ValueError
                ):
                    check_schema({"type": "object", position: wrap(child)})
        self.assertEqual(
            check_schema(
                {
                    "type": "object",
                    "properties": {"allowed": True},
                    "additionalProperties": False,
                }
            )["additionalProperties"],
            False,
        )

    def test_accepts_schema_keyword_names_in_fields_and_literals(self):
        from calculator_builder.contract import Package

        schema = {
            "type": "object",
            "properties": {"pattern": {"type": "string"}, "$ref": {"type": "string"}},
            "$defs": {"pattern": {"type": "string"}},
            "const": {"pattern": "plain", "$ref": "data"},
            "examples": [{"pattern": "plain", "$ref": "data"}],
            "default": {"pattern": "plain", "$ref": "data"},
        }
        for field in ("input_schema", "output_schema"):
            with self.subTest(field=field):
                payload = package()
                payload["methods"][0][field] = schema
                result = Package.model_validate(payload)
                self.assertEqual(getattr(result.methods[0], field), schema)

    def test_rejects_library_source_names_before_execution(self):
        from calculator_builder.contract import Package
        from pydantic import ValidationError

        for name in (
            "json",
            "sys",
            "dataclasses",
            "mcp",
            "anyio",
            "pydantic",
            "jsonschema",
            "httpx",
            "attrs",
            "source_names",
        ):
            payload = package()
            payload["sources"][f"{name}.py"] = payload["sources"].pop("calculation.py")
            payload["methods"][0]["handler"] = f"{name}:calculate"
            with self.subTest(name=name), self.assertRaisesRegex(
                ValidationError, "reserved"
            ):
                Package.model_validate(payload)

    def test_rejects_other_schema_dialects_in_active_subschemas(self):
        from calculator_builder.contract import Package
        from pydantic import ValidationError

        for nested in (False, True):
            schema = {
                "$schema": "http://json-schema.org/draft-07/schema#",
                "type": "object",
            }
            payload = package()
            payload["methods"][0]["input_schema"] = (
                {"type": "object", "properties": {"record": schema}}
                if nested
                else schema
            )
            with self.subTest(nested=nested), self.assertRaisesRegex(
                ValidationError, "2020-12"
            ):
                Package.model_validate(payload)

    def test_rejects_regex_schema_keywords_before_execution(self):
        from calculator_builder.contract import Package
        from pydantic import ValidationError

        for keyword, value in [
            ("pattern", "(a+)+$"),
            ("patternProperties", {"(a+)+$": {}}),
        ]:
            payload = package()
            payload["methods"][0]["output_schema"]["properties"]["pressure"] = {
                keyword: value
            }
            with self.subTest(keyword=keyword), self.assertRaises(ValidationError):
                Package.model_validate(payload)

    def test_accepts_complete_package_without_executing_source(self):
        try:
            from calculator_builder.contract import Package
        except ImportError:
            self.fail("Package contract is not implemented")
        payload = package()
        payload["sources"][
            "calculation.py"
        ] += "\nraise RuntimeError('must not execute')\n"
        result = Package.model_validate(payload)
        self.assertEqual(result.id, "pressure")
        self.assertEqual(result.assets, [])

    def test_rejects_paths_duplicates_reserved_names_and_invalid_schemas(self):
        from calculator_builder.contract import Package
        from pydantic import ValidationError

        changes = [
            {"sources": {"../outside.py": "pass"}},
            {"sources": {"server.py": "pass"}},
            {"sources": {"calculation.py": "def broken("}},
            {"methods": []},
            {"methods": package()["methods"] * 2},
            {"sources": {}},
            {"id": "../x"},
            {"title": " "},
            {"methods": [{**package()["methods"][0], "name": "get_calculator_spec"}]},
            {"methods": [{**package()["methods"][0], "handler": "missing:compute"}]},
            {
                "methods": [
                    {
                        **package()["methods"][0],
                        "input_schema": {
                            "type": "object",
                            "$ref": "https://secret.invalid/schema",
                        },
                    }
                ]
            },
            {
                "methods": [
                    {**package()["methods"][0], "output_schema": {"type": "mystery"}}
                ]
            },
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Package.model_validate({**package(), **change})


if __name__ == "__main__":
    unittest.main()
