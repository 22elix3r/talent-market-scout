#!/usr/bin/env python3
"""Generate typed TypeScript interfaces directly from FastAPI's OpenAPI 3.1 schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scout.api.app import create_app


def _ts_type(schema: dict[str, Any], defs: dict[str, Any]) -> str:
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if "anyOf" in schema:
        parts = [_ts_type(sub, defs) for sub in schema["anyOf"]]
        deduped = list(dict.fromkeys(parts))
        return " | ".join(deduped)
    if "oneOf" in schema:
        parts = [_ts_type(sub, defs) for sub in schema["oneOf"]]
        return " | ".join(dict.fromkeys(parts))
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])
    if "const" in schema:
        return json.dumps(schema["const"])

    t = schema.get("type")
    if t == "null":
        return "null"
    if t == "boolean":
        return "boolean"
    if t in {"integer", "number"}:
        return "number"
    if t == "string":
        return "string"
    if t == "array":
        item_t = _ts_type(schema.get("items", {}), defs)
        if " | " in item_t:
            return f"({item_t})[]"
        return f"{item_t}[]"
    if t == "object":
        addl = schema.get("additionalProperties")
        if isinstance(addl, dict):
            return f"Record<string, {_ts_type(addl, defs)}>"
        return "Record<string, unknown>"
    return "unknown"


def generate_typescript(openapi: dict[str, Any]) -> str:
    schemas: dict[str, Any] = openapi.get("components", {}).get("schemas", {})
    lines: list[str] = [
        "/*",
        " * AUTO-GENERATED FROM FASTAPI OPENAPI SCHEMA — DO NOT EDIT BY HAND.",
        " * Regenerate via: uv run python scripts/generate_openapi_ts.py",
        " */",
        "",
    ]

    for name in sorted(schemas.keys()):
        defn = schemas[name]
        props = defn.get("properties")
        if not isinstance(props, dict):
            lines.append(f"export type {name} = {_ts_type(defn, schemas)};")
            lines.append("")
            continue

        required = set(defn.get("required", []))
        lines.append(f"export interface {name} {{")
        for prop_name, prop_schema in props.items():
            opt = "" if prop_name in required else "?"
            ts_t = _ts_type(prop_schema, schemas)
            lines.append(f"  {prop_name}{opt}: {ts_t};")
        lines.append("}")
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    app = create_app()
    spec = app.openapi()
    ts_code = generate_typescript(spec)
    out_path = Path("web/src/lib/api-types.ts")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(ts_code, encoding="utf-8")
    spec_path = Path("docs/openapi.json")
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(ts_code)} chars) and {spec_path}")


if __name__ == "__main__":
    main()
