#!/usr/bin/env python3
"""Build deterministic QMX plugin ZIPs and QMX-compatible tree digests."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import stat
import struct
import sys
import zipfile
from pathlib import Path
from typing import Any

from validate_catalog import CatalogError, ROOT, _contained, validate_catalog

ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
MANIFEST_SCALARS = {
    "id": re.compile(r"^id:\s*([^\s#]+)\s*$", re.MULTILINE),
    "version": re.compile(r"^version:\s*([^\s#]+)\s*$", re.MULTILINE),
    "trust_tier": re.compile(r"^trust_tier:\s*([^\s#]+)\s*$", re.MULTILINE),
}


class BuildError(ValueError):
    """A package cannot be built safely."""


def package_files(package_dir: Path) -> dict[str, bytes]:
    """Read a regular-file-only package tree in deterministic path order."""
    if package_dir.is_symlink() or not package_dir.is_dir():
        raise BuildError("package root must be a real directory")
    contents: dict[str, bytes] = {}
    for base, dirs, names in os.walk(package_dir, followlinks=False):
        dirs.sort()
        names.sort()
        for name in dirs + names:
            candidate = Path(base) / name
            if candidate.is_symlink():
                raise BuildError(f"symlink is forbidden: {candidate.relative_to(package_dir)}")
        for name in names:
            candidate = Path(base) / name
            info = candidate.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise BuildError(f"special file is forbidden: {candidate}")
            relative = candidate.relative_to(package_dir).as_posix()
            if relative != relative.strip() or "\\" in relative or "\x00" in relative:
                raise BuildError(f"unsafe package path: {relative!r}")
            if any(part in {"", ".", ".."} for part in relative.split("/")):
                raise BuildError(f"non-normalized package path: {relative!r}")
            contents[relative] = candidate.read_bytes()
    return dict(sorted(contents.items()))


def tree_sha256(contents: dict[str, bytes]) -> str:
    """Match QMX brain.plugins.package._result_from_contents exactly."""
    digest = hashlib.sha256()
    for path in sorted(contents):
        encoded = path.encode("utf-8")
        data = contents[path]
        digest.update(struct.pack(">I", len(encoded)))
        digest.update(encoded)
        digest.update(struct.pack(">Q", len(data)))
        digest.update(data)
    return digest.hexdigest()


def build_archive(package_dir: Path) -> tuple[bytes, str]:
    """Return deterministic ZIP bytes and their normalized tree SHA-256."""
    contents = package_files(package_dir)
    if not contents:
        raise BuildError("package is empty")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative, data in contents.items():
            info = zipfile.ZipInfo(relative, date_time=ZIP_TIMESTAMP)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            info.flag_bits |= 0x800  # UTF-8 names, even for ASCII-only packages.
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return stream.getvalue(), tree_sha256(contents)


def _manifest_value(package_dir: Path, key: str) -> str:
    """Extract one required top-level scalar from the manifest's fixed shape."""
    text = (package_dir / "qmx-plugin.yaml").read_text(encoding="utf-8")
    match = MANIFEST_SCALARS[key].search(text)
    if match is None:
        raise BuildError(f"manifest is missing top-level scalar: {key}")
    return match.group(1).strip("\"'")


def check_manifest(package_dir: Path, plugin: dict[str, Any]) -> None:
    """Keep the catalog identity aligned with the installable manifest."""
    for key in ("id", "version", "trust_tier"):
        actual = _manifest_value(package_dir, key)
        if actual != plugin[key]:
            raise BuildError(f"manifest {key}={actual!r} does not match catalog {plugin[key]!r}")
    text = (package_dir / "qmx-plugin.yaml").read_text(encoding="utf-8")
    if not re.search(r"^  readable_paths:\n    - \$WORKSPACE\s*$", text, re.MULTILINE):
        raise BuildError("manifest readable_paths must grant only $WORKSPACE")
    if not re.search(r'^  qimingxing:\s*"([^"]+)"\s*$', text, re.MULTILINE):
        raise BuildError("manifest is missing engines.qimingxing")
    if not re.search(r"^platforms:\s*\[darwin\]\s*$", text, re.MULTILINE):
        raise BuildError("DSH seed package must target darwin")


def select_plugin(catalog: dict[str, Any], plugin_id: str, root: Path = ROOT) -> tuple[dict[str, Any], Path]:
    matches = [plugin for plugin in catalog["plugins"] if plugin["id"] == plugin_id]
    if len(matches) != 1:
        raise BuildError(f"expected exactly one catalog entry for {plugin_id}")
    plugin = matches[0]
    package_dir = _contained(root / "packages", Path(plugin_id), plugin_id)
    return plugin, package_dir


def package_plugin(plugin_id: str, root: Path = ROOT) -> tuple[bytes, str, dict[str, Any]]:
    catalog = validate_catalog(root=root)
    plugin, package_dir = select_plugin(catalog, plugin_id, root)
    check_manifest(package_dir, plugin)
    data, tree_hash = build_archive(package_dir)
    return data, tree_hash, plugin


def write_archive(output: Path, data: bytes) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(output)
    finally:
        if temporary.exists():
            temporary.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin", required=True, help="catalog plugin id")
    parser.add_argument("--output", type=Path, help="archive path (default: dist/<id>-<version>.zip)")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    parser.add_argument("--check", action="store_true", help="compare deterministic output without writing")
    args = parser.parse_args(argv)
    try:
        data, tree_hash, plugin = package_plugin(args.plugin, args.root)
        output = args.output or args.root / "dist" / f"{plugin['id']}-{plugin['version']}.zip"
        archive_hash = hashlib.sha256(data).hexdigest()
        if args.check:
            if not output.is_file():
                raise BuildError(f"archive does not exist: {output}")
            if output.read_bytes() != data:
                raise BuildError(f"archive is not deterministic/current: {output}")
            print(f"archive check passed: {output}")
        else:
            write_archive(output, data)
            print(f"wrote {output}")
        print(json.dumps({
            "archive_sha256": archive_hash,
            "archive_size": len(data),
            "tree_sha256": tree_hash,
        }, indent=2))
    except (CatalogError, BuildError, OSError) as exc:
        print(f"package build failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
