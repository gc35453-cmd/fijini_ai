#!/usr/bin/env python3
"""Generate a human-readable inventory from docs/openapi.json."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _schema_ref(schema: Dict[str, Any]) -> Optional[str]:
    if not isinstance(schema, dict):
        return None
    ref = schema.get("$ref")
    if isinstance(ref, str):
        return ref
    if "items" in schema and isinstance(schema["items"], dict):
        items_ref = schema["items"].get("$ref")
        if isinstance(items_ref, str):
            return f"array[{items_ref}]"
    return None


def _extract_content_schema(content: Dict[str, Any]) -> Optional[str]:
    if not isinstance(content, dict):
        return None
    for mime in ("application/json", "application/*+json", "text/plain"):
        if mime in content:
            schema = content[mime].get("schema")
            ref = _schema_ref(schema)
            if ref:
                return f"{mime}: {ref}"
    for mime, payload in content.items():
        if isinstance(payload, dict):
            schema = payload.get("schema")
            ref = _schema_ref(schema)
            if ref:
                return f"{mime}: {ref}"
    return None


def _format_parameters(parameters: Iterable[Dict[str, Any]]) -> List[str]:
    output: List[str] = []
    for param in parameters:
        name = param.get("name")
        location = param.get("in")
        required = param.get("required")
        schema = param.get("schema")
        schema_ref = _schema_ref(schema)
        schema_type = None
        if isinstance(schema, dict):
            schema_type = schema.get("type")
        bits = [str(name), f"in:{location}", f"required:{required}"]
        if schema_ref:
            bits.append(f"schema:{schema_ref}")
        elif schema_type:
            bits.append(f"schema:{schema_type}")
        output.append(" ".join(bits))
    return output


def generate_inventory(spec: Dict[str, Any]) -> str:
    paths = spec.get("paths", {})
    info = spec.get("info", {})
    lines: List[str] = []
    lines.append("OpenAPI Inventory")
    lines.append("=")
    lines.append("")
    lines.append(f"Title: {info.get('title', 'Unknown')}")
    lines.append(f"Version: {info.get('version', 'Unknown')}")
    lines.append(f"OpenAPI: {spec.get('openapi', 'Unknown')}")
    lines.append(f"Paths: {len(paths)}")
    op_count = sum(len(methods) for methods in paths.values())
    lines.append(f"Operations: {op_count}")
    lines.append("")

    for path in sorted(paths.keys()):
        methods = paths[path]
        for method in sorted(methods.keys()):
            op = methods[method]
            lines.append(f"{method.upper()} {path}")
            if op.get("summary"):
                lines.append(f"  summary: {op['summary']}")
            if op.get("operationId"):
                lines.append(f"  operationId: {op['operationId']}")
            if op.get("tags"):
                lines.append("  tags: " + ", ".join(op["tags"]))
            if op.get("security"):
                lines.append("  security: " + json.dumps(op["security"]))
            parameters = op.get("parameters") or []
            if parameters:
                lines.append("  parameters:")
                for entry in _format_parameters(parameters):
                    lines.append(f"    - {entry}")
            request_body = op.get("requestBody")
            if request_body:
                content = request_body.get("content", {})
                schema_desc = _extract_content_schema(content)
                if schema_desc:
                    lines.append(f"  requestBody: {schema_desc}")
            responses = op.get("responses") or {}
            if responses:
                lines.append("  responses:")
                for status_code in sorted(responses.keys()):
                    resp = responses[status_code]
                    desc = resp.get("description")
                    content = resp.get("content", {})
                    schema_desc = _extract_content_schema(content)
                    line = f"    - {status_code}"
                    if desc:
                        line += f": {desc}"
                    if schema_desc:
                        line += f" ({schema_desc})"
                    lines.append(line)
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate OpenAPI inventory text.")
    parser.add_argument(
        "--input",
        default="docs/openapi.json",
        help="Path to OpenAPI JSON file.",
    )
    parser.add_argument(
        "--output",
        default="docs/openapi_inventory.txt",
        help="Path to write inventory text.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)

    spec = json.loads(input_path.read_text(encoding="utf-8"))
    inventory = generate_inventory(spec)
    output_path.write_text(inventory, encoding="utf-8")


if __name__ == "__main__":
    main()
