"""QMX Tier-1 adapter for DSH @deepseek-ai/dsh-tool-fs-search.

Upstream: https://github.com/deepseek-ai/deepseek-harness
Commit: da0d9842537f4ce472691d53ad9467eaa5a0b0a8
License: MIT (see LICENSE and UPSTREAM.md)

This is a dependency-free Python port of the model-facing glob/grep contract.
It intentionally uses no shell, no network, and no writes.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

GLOB_MAX_RESULTS = 100
GREP_MAX_MATCHES = 250
GREP_MAX_LINE_BYTES = 2000
MAX_FILE_BYTES = 5 * 1024 * 1024
VCS_DIRS = {".git", ".hg", ".svn"}


def _root(raw: Any) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("path must be a non-empty absolute directory")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("path must be absolute")
    path = path.resolve(strict=True)
    if not path.is_dir():
        raise ValueError("path must be a directory")
    return path


def _files(root: Path):
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in VCS_DIRS and not (Path(base) / d).is_symlink())
        for name in sorted(names):
            candidate = Path(base) / name
            try:
                resolved = candidate.resolve(strict=True)
            except OSError:
                continue
            if root != resolved and root not in resolved.parents:
                continue
            if candidate.is_symlink() or not candidate.is_file():
                continue
            yield candidate


def _glob(args: dict[str, Any]) -> dict[str, Any]:
    pattern = args.get("pattern")
    if not isinstance(pattern, str) or not pattern or "\x00" in pattern:
        raise ValueError("pattern must be a non-empty glob string")
    root = _root(args.get("path"))
    matches: list[tuple[float, str]] = []
    for path in _files(root):
        relative = path.relative_to(root).as_posix()
        name = path.name
        if "/" not in pattern:
            hit = fnmatch.fnmatchcase(name, pattern)
        else:
            hit = fnmatch.fnmatchcase(relative, pattern) or path.match(pattern)
        if hit:
            try:
                modified = path.stat().st_mtime
            except OSError:
                modified = 0.0
            matches.append((modified, relative))
    matches.sort(key=lambda item: (-item[0], item[1]))
    shown = [relative for _, relative in matches[:GLOB_MAX_RESULTS]]
    truncated = len(matches) > GLOB_MAX_RESULTS
    output = "\n".join(shown) if shown else "No files found"
    if truncated:
        output += f"\n[{len(matches) - GLOB_MAX_RESULTS} more paths omitted]"
    return {"ok": True, "output": output, "structured_value": {"paths": shown, "truncated": truncated}}


def _grep(args: dict[str, Any]) -> dict[str, Any]:
    pattern = args.get("pattern")
    if not isinstance(pattern, str) or not pattern or "\x00" in pattern:
        raise ValueError("pattern must be a non-empty regular expression")
    include = args.get("include")
    if include is not None and (not isinstance(include, str) or not include.strip() or "," in include or include.startswith("!")):
        raise ValueError("include must be one positive glob")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regular expression: {exc.msg}") from exc
    root = _root(args.get("path"))
    found: list[dict[str, Any]] = []
    for path in _files(root):
        if include and not fnmatch.fnmatchcase(path.name, include):
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if not regex.search(line):
                continue
            preview = line[:GREP_MAX_LINE_BYTES]
            found.append({"path": path.relative_to(root).as_posix(), "line": number, "text": preview})
            if len(found) >= GREP_MAX_MATCHES:
                break
        if len(found) >= GREP_MAX_MATCHES:
            break
    truncated = len(found) >= GREP_MAX_MATCHES
    if not found:
        output = "No matches found"
    else:
        grouped: list[str] = []
        current = ""
        for match in found:
            if match["path"] != current:
                current = match["path"]
                grouped.append(current)
            grouped.append(f"Line {match['line']}: {match['text']}")
        output = "\n".join(grouped)
    if truncated:
        output += f"\n[match cap {GREP_MAX_MATCHES} reached]"
    return {"ok": True, "output": output, "structured_value": {"matches": found, "truncated": truncated}}


def _dispatch(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "glob":
        return _glob(args)
    if name == "grep":
        return _grep(args)
    raise LookupError(f"unknown tool: {name}")


def main() -> None:
    for raw in sys.stdin:
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError("invalid JSON-RPC envelope")
            request_id = request.get("id")
            if request.get("method") != "plugin.call_tool":
                response = {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "unknown method"}}
            else:
                params = request.get("params") or {}
                result = _dispatch(str(params.get("name") or ""), dict(params.get("arguments") or {}))
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except Exception as exc:
            response = {"jsonrpc": "2.0", "id": locals().get("request_id"), "error": {"code": -32000, "message": str(exc)}}
        sys.stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
