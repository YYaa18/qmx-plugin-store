# QMX Plugin Store

[![CI](https://github.com/YYaa18/qmx-plugin-store/actions/workflows/ci.yml/badge.svg)](https://github.com/YYaa18/qmx-plugin-store/actions/workflows/ci.yml)

A curated catalog of DSH-compatible plugins for Qimingxing, published at
`YYaa18/qmx-plugin-store`. This repository is the catalog and release source;
QMX installs hash-verified ZIP archives from GitHub Releases.

## Current catalog

| Plugin | Version | Category | Upstream |
| --- | --- | --- | --- |
| `dsh_fs_search` | 0.1.0 | filesystem | `@deepseek-ai/dsh-tool-fs-search` 0.2.3-alpha.4 |

All entries are `sandboxed`, MIT-licensed, and source-attributed. The seed
plugin provides read-only DSH-compatible `glob` and `grep` tools on macOS.
Its manifest grants read access only to `$WORKSPACE`, with no write, network,
or host capabilities.

## Validate and build

Python 3.9+ is sufficient; there are no third-party dependencies.

```sh
python3 tools/validate_catalog.py
python3 -m unittest discover -s tests -v
python3 tools/build_package.py --plugin dsh_fs_search --output dist/dsh_fs_search-0.1.0.zip
python3 tools/build_package.py --plugin dsh_fs_search --output dist/dsh_fs_search-0.1.0.zip --check
```

The builder reads all regular files below the selected `packages/<id>` tree,
rejects symlinks/special files and unsafe paths, and emits a deterministic ZIP.
File order, timestamps, permissions, and compression settings are fixed. The
catalog records both the archive SHA-256 and QMX's normalized tree SHA-256.
The tree digest matches `brain/plugins/package.py`: sorted relative UTF-8 paths,
then big-endian unsigned 32-bit path length, path bytes, big-endian unsigned
64-bit content length, and content bytes.

`--check` builds in memory and compares it with the output file without
modifying anything. CI runs this check after refreshing catalog hashes.

## Release process

Releases are explicit and never performed by CI. After validation and review:

```sh
# Package locally, refresh archive_size/archive_sha256/tree_sha256, validate.
python3 tools/release.py --plugin dsh_fs_search

# Network operation: create/upload the GitHub Release using gh.
python3 tools/release.py --plugin dsh_fs_search --upload

# Alternative: write catalog metadata without uploading.
python3 tools/release.py --plugin dsh_fs_search --update-catalog
```

`--upload` requires an authenticated `gh` CLI and a public GitHub remote. It
updates the catalog and uploads only the generated archive; it does not commit
or push. Review and commit the refreshed `catalog.json` separately. A release
tag follows `<plugin_id>-v<version>` and its asset is
`<plugin_id>-<version>.zip`. Published archives must remain immutable.

## Repository layout

- `catalog.json`: machine-readable store and plugin metadata.
- `schema/catalog.schema.json`: JSON Schema (draft 2020-12).
- `packages/`: source trees for installable plugin archives.
- `tools/validate_catalog.py`: schema, invariant, containment, and hash checks.
- `tools/build_package.py`: deterministic archive builder with `--check`.
- `tools/release.py`: local packaging and opt-in `gh release upload`.
- `tests/test_catalog.py`: standard-library unit and integration tests.

The validator implements the JSON Schema keywords used by the checked-in
schema with no external dependency. It supports local `$ref`, object/array/
scalar types, required properties, enums/constants, string and numeric bounds,
patterns, uniqueness, URI formats, and date-time validation. Unknown keywords
fail closed rather than being silently ignored.
