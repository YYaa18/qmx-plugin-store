# DSH File Search for QMX

DSH-compatible, read-only `glob` and `grep` tools for Qimingxing.

- Plugin ID: `dsh_fs_search`
- QMX package version: `0.1.0`
- QMX engine: `>=2.4.0 <3.0.0`
- Platform: macOS (`darwin`)
- Trust tier: `sandboxed`

## Tools

### `glob`

Discover files by glob pattern, including hidden files and excluding VCS metadata
(`.git`, `.hg`, `.svn`). Patterns without `/` match basenames at any depth.
Results are ordered by descending modification time, then path. At most 100
paths are returned.

```json
{"pattern": "*.py", "path": "/absolute/path/to/workspace"}
```

### `grep`

Search UTF-8 text using a Python regular expression. An optional `include`
is one positive filename glob. Results are grouped by path in the text output
and returned as structured matches with path, line number, and a preview of at
most 2,000 characters. At most 250 matches are returned.

```json
{"pattern": "TODO|FIXME", "path": "/absolute/path/to/workspace", "include": "*.py"}
```

Both tools require an absolute directory path, skip symlinks and files over
5 MiB during grep, perform no writes or network access, and spawn no external
processes. The manifest grants read access only to `$WORKSPACE`; QMX enforces
that boundary independently of the adapter's path checks.

## Installation

Install the archive listed in the store's root `catalog.json` through QMX's
plugin installation flow. Do not install files directly from this source
checkout. QMX verifies the archive SHA-256 before importing it.

## Development

From the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 tools/validate_catalog.py
python3 tools/build_package.py --plugin dsh_fs_search --output dist/dsh_fs_search-0.1.0.zip
python3 tools/build_package.py --plugin dsh_fs_search --output dist/dsh_fs_search-0.1.0.zip --check
```

The implementation is a dependency-free Python compatibility port, not the
upstream TypeScript executed verbatim. See `UPSTREAM.md` for the pinned source
and `LICENSE` for the MIT license.
