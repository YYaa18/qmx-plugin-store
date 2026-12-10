#!/usr/bin/env python3
"""Package a plugin and optionally refresh the catalog or upload with gh.

Local packaging is the default. Network access occurs only with ``--upload``.
This tool never creates a GitHub repository, commits, or pushes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from build_package import BuildError, package_plugin, write_archive
from validate_catalog import CatalogError, DEFAULT_CATALOG, ROOT, load_json, validate_catalog

REPOSITORY = "YYaa18/qmx-plugin-store"


def update_catalog(path: Path, plugin_id: str, data: bytes, tree_hash: str) -> dict[str, Any]:
    """Atomically refresh release metadata and advance the catalog revision."""
    catalog = load_json(path)
    validate_catalog(path)
    matches = [plugin for plugin in catalog["plugins"] if plugin["id"] == plugin_id]
    if len(matches) != 1:
        raise BuildError(f"expected exactly one catalog entry for {plugin_id}")
    plugin = matches[0]
    plugin.update({
        "archive_sha256": hashlib.sha256(data).hexdigest(),
        "archive_size": len(data),
        "tree_sha256": tree_hash,
    })
    catalog["store"]["catalog_revision"] += 1
    catalog["store"]["published_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    validate_catalog(path)
    return catalog


def upload_release(plugin: dict[str, Any], archive: Path) -> None:
    """Create the tagged release if needed, then upload its immutable asset."""
    tag = f"{plugin['id']}-v{plugin['version']}"
    common = ["--repo", REPOSITORY]
    exists = subprocess.run(
        ["gh", "release", "view", tag, *common],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if exists.returncode != 0:
        subprocess.run(
            [
                "gh", "release", "create", tag, *common,
                "--title", f"{plugin['name']} v{plugin['version']}",
                "--notes", f"Curated QMX plugin {plugin['id']} {plugin['version']}.",
            ],
            check=True,
        )
    subprocess.run(
        ["gh", "release", "upload", tag, str(archive), *common],
        check=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin", required=True)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output-dir", type=Path, help="default: <root>/dist")
    parser.add_argument("--update-catalog", action="store_true", help="refresh local catalog hashes")
    parser.add_argument("--upload", action="store_true", help="upload via gh and refresh catalog")
    args = parser.parse_args(argv)
    try:
        data, tree_hash, plugin = package_plugin(args.plugin, args.root)
        output_dir = args.output_dir or args.root / "dist"
        archive = output_dir / f"{plugin['id']}-{plugin['version']}.zip"
        write_archive(archive, data)
        if args.update_catalog or args.upload:
            update_catalog(args.catalog, args.plugin, data, tree_hash)
        if args.upload:
            upload_release(plugin, archive)
    except (CatalogError, BuildError, OSError, subprocess.CalledProcessError) as exc:
        print(f"release failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "archive": str(archive),
        "archive_sha256": hashlib.sha256(data).hexdigest(),
        "archive_size": len(data),
        "tree_sha256": tree_hash,
        "uploaded": args.upload,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
