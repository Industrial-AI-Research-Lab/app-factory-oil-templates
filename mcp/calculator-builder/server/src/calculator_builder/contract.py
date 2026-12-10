import ast
import json
import re
from pathlib import PurePosixPath
from typing import Annotated, Any

from jsonschema import Draft202012Validator, SchemaError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .source_names import check_source_names

Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
SourceName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}\.py$")]


def check_schema(schema):
    if len(json.dumps(schema, allow_nan=False)) > 32000:
        raise ValueError("Schema exceeds 32000 characters")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError("Invalid JSON Schema") from exc

    def walk(value):
        if not isinstance(value, dict):
            return
        if (
            "$schema" in value
            and value["$schema"].rstrip("#")
            != "https://json-schema.org/draft/2020-12/schema"
        ):
            raise ValueError("Only JSON Schema 2020-12 is supported")
        if any(key in value for key in ("$ref", "$dynamicRef", "$recursiveRef")):
            raise ValueError("Schema references are not supported")
        if any(key in value for key in ("pattern", "patternProperties")):
            raise ValueError("Schema regular expressions are not supported")
        for key in ("properties", "$defs", "dependentSchemas"):
            for child in value.get(key, {}).values():
                walk(child)
        for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
            for child in value.get(key, []):
                walk(child)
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
        ):
            walk(value.get(key))

    walk(schema)
    if schema.get("type") != "object":
        raise ValueError("Top-level schema must have type object")
    return schema


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Method(StrictModel):
    name: Identifier
    description: Label
    handler: Annotated[
        str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$")
    ]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    example: dict[str, Any]

    @field_validator("input_schema", "output_schema")
    @classmethod
    def valid_schema(cls, value):
        return check_schema(value)


class Asset(StrictModel):
    path: str = Field(
        description="Path relative to models/. Shared directory prefixes must use consistent casing. Directory names must not end in a period or equal CON, PRN, AUX, NUL, COM1-COM9 or LPT1-LPT9 (case-insensitive)."
    )
    url: Annotated[str, StringConstraints(min_length=1, max_length=8192)]
    size: Annotated[int, Field(gt=0, le=100 * 1024 * 1024)]
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

    @field_validator("path")
    @classmethod
    def relative_model_file(cls, value):
        path = PurePosixPath(value)
        if (
            not re.fullmatch(r"[a-zA-Z0-9_./-]{1,160}", value)
            or value != str(path)
            or path.is_absolute()
            or any(part in ("..", ".") or part.startswith(".") for part in path.parts)
            or path.suffix not in (".safetensors", ".json", ".txt", ".model")
        ):
            raise ValueError("Invalid model-relative file path")
        if any(
            part.endswith(".")
            or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", part.lower())
            for part in path.parts[:-1]
        ):
            raise ValueError(
                "Model directories must not end in a period or use Windows device names"
            )
        return value


class Package(StrictModel):
    id: Identifier
    version: Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]
    title: Label
    description: Label
    assumptions: list[Label] = Field(min_length=1, max_length=32)
    sources: dict[SourceName, str] = Field(
        min_length=1,
        max_length=16,
        description="Flat filenames such as calculation.py mapped to Python source strings. No directories; server.py, runtime.py, source_names.py, Python standard-library and installed dependency module names are reserved. Runtime image dependencies are checked before execution.",
    )
    methods: list[Method] = Field(min_length=1, max_length=16)
    assets: list[Asset] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def consistent_package(self):
        encoded = json.dumps(self.model_dump(), allow_nan=False)
        if len(encoded.encode()) > 1024 * 1024:
            raise ValueError("Package metadata and sources exceed 1 MiB")
        check_source_names(self.sources)
        functions = set()
        for name, source in self.sources.items():
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError) as exc:
                raise ValueError(f"Invalid Python syntax in {name}") from exc
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    functions.add(f"{name[:-3]}:{node.name}")
        names = [method.name for method in self.methods]
        if len(set(names)) != len(names) or "get_calculator_spec" in names:
            raise ValueError("Duplicate or reserved method name")
        if any(method.handler not in functions for method in self.methods):
            raise ValueError(
                "Handler must name a synchronous top-level source function"
            )
        paths = [asset.path.lower() for asset in self.assets]
        if len(set(paths)) != len(paths):
            raise ValueError("Duplicate asset path")
        if any(a.startswith(b + "/") for a in paths for b in paths if a != b):
            raise ValueError("Asset paths overlap")
        directories = {}
        for asset in self.assets:
            for parent in PurePosixPath(asset.path).parents[:-1]:
                name = str(parent)
                if directories.setdefault(name.lower(), name) != name:
                    raise ValueError("Asset directory casing must be consistent")
        if sum(asset.size for asset in self.assets) > 100 * 1024 * 1024:
            raise ValueError("Model files exceed 100 MiB")
        return self
