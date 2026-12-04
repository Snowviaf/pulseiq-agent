"""Reduce an OpenAPI document to what the wire contract promises, so two documents can be compared.

The hand-written contract composes schemas (``allOf`` with the shared RequestContext, closed with
``unevaluatedProperties``) and FastAPI flattens them (one object, ``additionalProperties: false``).
Both are reduced to the same summary per operation:

* path, method, operationId, tags, effective security schemes;
* request body: closed or open, required fields, and each field's types, maxLength, pattern, enum;
* responses: status codes, media types, header names; and for JSON (non-problem) bodies the
  required fields and each field's types.

Problem Details bodies are compared by media type and headers only. Their schema is the shared
Nova definition (owned by the API team); the unit tests check the bodies the service really sends.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

SHARED_FILE = "_shared/nova-common.yaml"
METHODS = ("get", "post", "put", "patch", "delete")


class Resolver:
    """Resolves ``$ref`` within a document and into the shared Nova components file."""

    def __init__(self, document: dict[str, Any], shared: dict[str, Any] | None) -> None:
        self._documents = {"": document, SHARED_FILE: shared or {}}

    def resolve(self, node: Any, current: str = "") -> tuple[Any, str]:
        """Follow ``$ref`` until a node without one; return it and the file it is in."""
        while isinstance(node, dict) and "$ref" in node:
            reference: str = node["$ref"]
            file_part, _, pointer = reference.partition("#")
            if file_part:
                current = file_part
            node = self._documents[current]
            for part in pointer.strip("/").split("/"):
                node = node[part]
        return node, current


def _types(schema: dict[str, Any], resolver: Resolver, current: str) -> frozenset[str]:
    schema, current = resolver.resolve(schema, current)
    if "anyOf" in schema or "oneOf" in schema:
        found: set[str] = set()
        for option in schema.get("anyOf", schema.get("oneOf", [])):
            found |= _types(option, resolver, current)
        return frozenset(found)
    declared = schema.get("type")
    if isinstance(declared, list):
        return frozenset(declared)
    return frozenset([declared]) if declared else frozenset()


def _effective_object(schema: Any, resolver: Resolver, current: str = "") -> dict[str, Any]:
    """Merge ``allOf`` branches into one object: properties, required, closed."""
    schema, current = resolver.resolve(schema, current)
    properties: dict[str, tuple[dict[str, Any], str]] = {}
    required: set[str] = set(schema.get("required", []))
    closed = (
        schema.get("additionalProperties") is False or schema.get("unevaluatedProperties") is False
    )
    for branch in schema.get("allOf", []):
        merged = _effective_object(branch, resolver, current)
        properties.update(merged["properties"])
        required |= merged["required"]
    for name, value in schema.get("properties", {}).items():
        properties[name] = (value, current)
    return {"properties": properties, "required": required, "closed": closed}


def _field_summary(schema: dict[str, Any], resolver: Resolver, current: str) -> dict[str, Any]:
    resolved, inner = resolver.resolve(schema, current)
    return {
        "types": sorted(_types(resolved, resolver, inner)),
        "maxLength": resolved.get("maxLength"),
        "pattern": resolved.get("pattern"),
        "enum": resolved.get("enum"),
    }


def _object_summary(schema: Any, resolver: Resolver, *, with_constraints: bool) -> dict[str, Any]:
    merged = _effective_object(schema, resolver)
    fields = {}
    for name, (value, current) in sorted(merged["properties"].items()):
        summary = _field_summary(value, resolver, current)
        fields[name] = summary if with_constraints else {"types": summary["types"]}
    result: dict[str, Any] = {"required": sorted(merged["required"]), "fields": fields}
    if with_constraints:
        result["closed"] = merged["closed"]
    return result


def summarise(document: dict[str, Any], shared: dict[str, Any] | None) -> dict[str, Any]:
    """The comparable summary of every operation in the document."""
    resolver = Resolver(document, shared)
    default_security = document.get("security", [])
    summary: dict[str, Any] = {}
    for path, path_item in sorted(document.get("paths", {}).items()):
        for method in METHODS:
            operation = path_item.get(method)
            if operation is None:
                continue
            security = operation.get("security", default_security)
            entry: dict[str, Any] = {
                "operationId": operation.get("operationId"),
                "tags": sorted(operation.get("tags", [])),
                "security": sorted({name for requirement in security for name in requirement}),
                "request": None,
                "responses": {},
            }
            body = operation.get("requestBody")
            if body is not None:
                body, _ = resolver.resolve(body)
                media = body.get("content", {}).get("application/json", {})
                entry["request"] = {
                    "required": bool(body.get("required")),
                    "schema": _object_summary(
                        media.get("schema", {}), resolver, with_constraints=True
                    ),
                }
            for status, response in sorted(operation.get("responses", {}).items()):
                response, current = resolver.resolve(response)
                content = response.get("content", {})
                described: dict[str, Any] = {
                    "media": sorted(content),
                    "headers": sorted(response.get("headers", {})),
                }
                json_body = content.get("application/json")
                if json_body is not None:
                    schema = json_body.get("schema", {})
                    if (
                        current
                        and isinstance(schema, dict)
                        and "$ref" in schema
                        and schema["$ref"].startswith("#")
                    ):
                        schema = {"$ref": f"{current}{schema['$ref']}"}
                    described["schema"] = _object_summary(schema, resolver, with_constraints=False)
                entry["responses"][status] = described
            summary[f"{method.upper()} {path}"] = entry
    return summary


def load_yaml(path: Path) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} does not hold a YAML mapping")  # noqa: TRY004
    return loaded


def differences(expected: Any, actual: Any, where: str = "") -> list[str]:
    """Every place two summaries differ, as readable lines."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        lines: list[str] = []
        for key in sorted(set(expected) | set(actual), key=str):
            here = f"{where}/{key}"
            if key not in actual:
                lines.append(f"{here}: in the contract, missing from the generated spec")
            elif key not in expected:
                lines.append(f"{here}: in the generated spec, missing from the contract")
            else:
                lines.extend(differences(expected[key], actual[key], here))
        return lines
    if expected != actual:
        return [f"{where}: contract {expected!r} but generated {actual!r}"]
    return []
