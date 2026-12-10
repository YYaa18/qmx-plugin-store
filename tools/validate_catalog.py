#!/usr/bin/env python3
"""Validate the curated catalog using its schema and store invariants.

The schema checker intentionally implements only the JSON Schema keywords used
by ``schema/catalog.schema.json``. It is dependency-free and fails closed on
unknown keywords, so a future schema change cannot silently weaken validation.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "catalog.json"
DEFAULT_SCHEMA = ROOT / "schema" / "catalog.schema.json"
RELEASE_ROOT = "https://github.com/YYaa18/qmx-plugin-store/releases/download"
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SUPPORTED_KEYWORDS = {
    "$schema", "$id", "$defs", "$ref", "title", "description", "type",
    "additionalProperties", "required", "properties", "items", "minItems",
    "uniqueItems", "minLength", "maxLength", "minimum", "maximum", "pattern",
    "enum", "const", "format", "anyOf",
}


class CatalogError(ValueError):
    """The catalog or schema is invalid."""


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise CatalogError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    """Load strict JSON, rejecting duplicate keys and non-finite numbers."""
    try:
        with path.open("r", encoding="utf-8") as stream:
            return json.load(
                stream,
                object_pairs_hook=_object,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    CatalogError(f"non-finite JSON number: {value}")
                ),
            )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot read {path}: {exc}") from exc


def _fail(location: str, message: str) -> None:
    raise CatalogError(f"{location}: {message}")


def _matches_type(value: Any, expected: str) -> bool:
    return {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": lambda: isinstance(value, bool),
        "null": lambda: value is None,
    }[expected]()


def _validate_format(value: str, fmt: str, location: str) -> None:
    if fmt == "date-time":
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise CatalogError(f"{location}: invalid date-time") from exc
        if parsed.tzinfo is None:
            _fail(location, "date-time must include a timezone")
    elif fmt in {"uri", "uri-reference"}:
        if fmt == "uri-reference" and value == "":
            return
        if any(char.isspace() for char in value):
            _fail(location, f"invalid {fmt}")
        try:
            parsed = urlparse(value)
        except ValueError as exc:
            raise CatalogError(f"{location}: invalid {fmt}") from exc
        if fmt == "uri" and not (parsed.scheme and (parsed.netloc or parsed.path)):
            _fail(location, f"invalid {fmt}")
    else:
        _fail(location, f"unsupported schema format: {fmt}")


def validate_schema_definition(schema: dict[str, Any], location: str = "schema") -> None:
    """Check every schema node, including otherwise unreferenced definitions."""
    unknown = set(schema) - SUPPORTED_KEYWORDS
    if unknown:
        _fail(location, f"unsupported schema keywords: {sorted(unknown)}")
    children: list[tuple[str, Any]] = []
    for key in ("$defs", "properties"):
        children.extend((f"{location}.{key}.{name}", child) for name, child in schema.get(key, {}).items())
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            children.append((f"{location}.{key}", schema[key]))
    children.extend((f"{location}.anyOf[{index}]", child) for index, child in enumerate(schema.get("anyOf", [])))
    for child_location, child in children:
        if not isinstance(child, dict):
            _fail(child_location, "schema node must be an object")
        validate_schema_definition(child, child_location)


def validate_schema(value: Any, schema: dict[str, Any], location: str = "$", _root: dict[str, Any] | None = None) -> None:
    """Validate a value against the supported local JSON Schema subset."""
    root = schema if _root is None else _root
    unknown = set(schema) - SUPPORTED_KEYWORDS
    if unknown:
        _fail(location, f"unsupported schema keywords: {sorted(unknown)}")
    if "$ref" in schema:
        reference = schema["$ref"]
        if not reference.startswith("#/"):
            _fail(location, f"only local schema references are supported: {reference}")
        target: Any = root
        try:
            for component in reference[2:].split("/"):
                target = target[component.replace("~1", "/").replace("~0", "~")]
        except (KeyError, TypeError) as exc:
            raise CatalogError(f"{location}: unresolved schema reference: {reference}") from exc
        validate_schema(value, target, location, root)
        return
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                validate_schema(value, option, location, root)
                break
            except CatalogError:
                pass
        else:
            _fail(location, "does not match any allowed schema")
    if "type" in schema:
        expected = schema["type"]
        choices = expected if isinstance(expected, list) else [expected]
        if not any(_matches_type(value, choice) for choice in choices):
            _fail(location, f"expected {expected}, got {type(value).__name__}")
    if "enum" in schema and value not in schema["enum"]:
        _fail(location, f"must be one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        _fail(location, f"must equal {schema['const']!r}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                _fail(location, f"missing required property: {key}")
        properties = schema.get("properties", {})
        for key, child in value.items():
            if key in properties:
                validate_schema(child, properties[key], f"{location}.{key}", root)
            elif schema.get("additionalProperties") is False:
                _fail(location, f"unexpected property: {key}")
            elif isinstance(schema.get("additionalProperties"), dict):
                validate_schema(child, schema["additionalProperties"], f"{location}.{key}", root)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            _fail(location, f"requires at least {schema['minItems']} items")
        if schema.get("uniqueItems"):
            encoded = [json.dumps(item, sort_keys=True) for item in value]
            if len(encoded) != len(set(encoded)):
                _fail(location, "items must be unique")
        if "items" in schema:
            for index, item in enumerate(value):
                validate_schema(item, schema["items"], f"{location}[{index}]", root)
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            _fail(location, f"requires at least {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            _fail(location, f"exceeds {schema['maxLength']} characters")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            _fail(location, f"does not match {schema['pattern']}")
        if "format" in schema:
            _validate_format(value, schema["format"], location)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            _fail(location, f"must be >= {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            _fail(location, f"must be <= {schema['maximum']}")


def _safe_relative(raw: str, label: str) -> Path:
    path = Path(raw)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise CatalogError(f"{label}: path must be normalized and relative")
    if "\\" in raw or "\x00" in raw:
        raise CatalogError(f"{label}: path contains a forbidden character")
    return path


def _contained(root: Path, relative: Path, label: str) -> Path:
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise CatalogError(f"{label}: path must be normalized and relative")
    resolved_root = root.resolve()
    current = resolved_root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise CatalogError(f"{label}: symlink path components are forbidden")
    candidate = current.resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise CatalogError(f"{label}: path escapes {root}") from exc
    return candidate


def validate_invariants(catalog: dict[str, Any], root: Path = ROOT) -> None:
    """Check cross-field rules and local source-tree containment."""
    store = catalog["store"]
    if store["id"] != "qmx-plugin-store":
        raise CatalogError("store.id must be qmx-plugin-store")
    if store["catalog_revision"] < 1:
        raise CatalogError("store.catalog_revision must be positive")
    seen: set[tuple[str, str]] = set()
    packages = root / "packages"
    for plugin in catalog["plugins"]:
        plugin_id = plugin["id"]
        label = f"plugins[{plugin_id}]"
        key = (plugin_id, plugin["version"])
        if key in seen:
            raise CatalogError(f"duplicate plugin version: {plugin_id} {plugin['version']}")
        seen.add(key)
        if IDENTIFIER.fullmatch(plugin_id) is None:
            raise CatalogError(f"{label}: invalid plugin id")
        if plugin["trust_tier"] != "sandboxed" or plugin["license"] != "MIT":
            raise CatalogError(f"{label}: curated entries must be sandboxed and MIT-licensed")
        source = plugin["source"]
        if COMMIT.fullmatch(source["commit"]) is None:
            raise CatalogError(f"{label}: source.commit must be a full lowercase Git SHA-1")
        _safe_relative(source["path"], f"{label}.source.path")
        expected_archive = f"{RELEASE_ROOT}/{plugin_id}-v{plugin['version']}/{plugin_id}-{plugin['version']}.zip"
        if plugin["archive_url"] != expected_archive:
            raise CatalogError(f"{label}: archive_url must be {expected_archive}")
        for field in ("archive_sha256", "tree_sha256"):
            if SHA256.fullmatch(plugin[field]) is None:
                raise CatalogError(f"{label}.{field}: expected lowercase SHA-256")
        if plugin["archive_size"] < 1:
            raise CatalogError(f"{label}: archive_size must be positive")
        package_root = _contained(packages, Path(plugin_id), label)
        if package_root == packages.resolve() or not package_root.is_dir():
            raise CatalogError(f"{label}: missing package directory")
        required = ("qmx-plugin.yaml", "README.md", "UPSTREAM.md", "LICENSE", "runtime/stdio_host.py")
        for filename in required:
            candidate = _contained(package_root, Path(filename), f"{label}.{filename}")
            if not candidate.is_file():
                raise CatalogError(f"{label}: missing package file: {filename}")
            if candidate.is_symlink():
                raise CatalogError(f"{label}: package files must not be symlinks: {filename}")


def validate_catalog(
    catalog_path: Path = DEFAULT_CATALOG,
    schema_path: Path = DEFAULT_SCHEMA,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Return a validated catalog or raise :class:`CatalogError`."""
    catalog = load_json(catalog_path)
    schema = load_json(schema_path)
    if not isinstance(catalog, dict) or not isinstance(schema, dict):
        raise CatalogError("catalog and schema roots must be objects")
    validate_schema_definition(schema)
    validate_schema(catalog, schema)
    validate_invariants(catalog, root)
    return catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    try:
        catalog = validate_catalog(args.catalog, args.schema, args.root)
    except CatalogError as exc:
        print(f"catalog validation failed: {exc}", file=sys.stderr)
        return 1
    print(f"catalog valid: {len(catalog['plugins'])} plugin(s), revision {catalog['store']['catalog_revision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
