"""Catalog, deterministic packaging, and DSH adapter regression tests."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_package
import release
import validate_catalog
from validate_catalog import CatalogError


def catalog_copy():
    return copy.deepcopy(validate_catalog.validate_catalog())


def write_catalog(directory: Path, catalog):
    path = directory / "catalog.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    return path


class CatalogTests(unittest.TestCase):
    def test_repository_catalog_is_valid_and_pinned(self):
        catalog = catalog_copy()
        self.assertEqual(catalog["schema_version"], 1)
        self.assertEqual(len(catalog["plugins"]), 1)
        plugin = catalog["plugins"][0]
        self.assertEqual(plugin["id"], "dsh_fs_search")
        self.assertEqual(plugin["version"], "0.1.1")
        self.assertEqual(plugin["source"], {
            "kind": "dsh-upstream",
            "package": "@deepseek-ai/dsh-tool-fs-search",
            "version": "0.2.3-alpha.4",
            "repository": "https://github.com/deepseek-ai/deepseek-harness",
            "commit": "da0d9842537f4ce472691d53ad9467eaa5a0b0a8",
            "path": "packages/fs/tool-fs-search",
        })
        self.assertEqual(plugin["engines"]["qimingxing"], ">=2.4.0 <3.0.0")
        self.assertEqual(plugin["archive_url"],
            "https://github.com/YYaa18/qmx-plugin-store/releases/download/"
            "dsh_fs_search-v0.1.1/dsh_fs_search-0.1.1.zip")

    def test_archive_and_tree_hashes_match_catalog(self):
        plugin = catalog_copy()["plugins"][0]
        data, tree_hash = build_package.build_archive(ROOT / "packages" / plugin["id"])
        self.assertEqual(hashlib.sha256(data).hexdigest(), plugin["archive_sha256"])
        self.assertEqual(len(data), plugin["archive_size"])
        self.assertEqual(tree_hash, plugin["tree_sha256"])

    def test_rejects_bad_hash_and_archive_url(self):
        for field, value in (("archive_sha256", "A" * 64), ("tree_sha256", "xyz"),
                             ("archive_url", "https://example.com/plugin.zip")):
            with self.subTest(field=field):
                catalog = catalog_copy()
                catalog["plugins"][0][field] = value
                with tempfile.TemporaryDirectory() as raw:
                    with self.assertRaises(CatalogError):
                        validate_catalog.validate_catalog(write_catalog(Path(raw), catalog))

    def test_rejects_source_path_traversal(self):
        catalog = catalog_copy()
        catalog["plugins"][0]["source"]["path"] = "packages/../../etc"
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(CatalogError):
                validate_catalog.validate_catalog(write_catalog(Path(raw), catalog))

    def test_rejects_plugin_id_escape(self):
        catalog = catalog_copy()
        catalog["plugins"][0]["id"] = "../outside"
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(CatalogError):
                validate_catalog.validate_catalog(write_catalog(Path(raw), catalog))

    def test_rejects_duplicate_versions(self):
        catalog = catalog_copy()
        catalog["plugins"].append(copy.deepcopy(catalog["plugins"][0]))
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(CatalogError):
                validate_catalog.validate_catalog(write_catalog(Path(raw), catalog))

    def test_rejects_unknown_schema_keyword(self):
        schema = validate_catalog.load_json(validate_catalog.DEFAULT_SCHEMA)
        schema["minProperties"] = 1
        with tempfile.TemporaryDirectory() as raw:
            schema_path = Path(raw) / "schema.json"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            with self.assertRaises(CatalogError):
                validate_catalog.validate_catalog(schema_path=schema_path)

    def test_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
            with self.assertRaises(CatalogError):
                validate_catalog.load_json(path)

    def test_missing_package_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            package = root / "packages" / "dsh_fs_search"
            package.mkdir(parents=True)
            for name in ("qmx-plugin.yaml", "README.md", "UPSTREAM.md", "LICENSE"):
                (package / name).write_text("fixture", encoding="utf-8")
            path = write_catalog(root, catalog_copy())
            with self.assertRaisesRegex(CatalogError, "runtime/stdio_host.py"):
                validate_catalog.validate_catalog(path, root=root)

    def test_package_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            real = root / "packages" / "real"
            real.mkdir(parents=True)
            (root / "packages" / "dsh_fs_search").symlink_to(real, target_is_directory=True)
            path = write_catalog(root, catalog_copy())
            with self.assertRaisesRegex(CatalogError, "symlink"):
                validate_catalog.validate_catalog(path, root=root)


class BuildTests(unittest.TestCase):
    def test_tree_hash_matches_qmx_algorithm(self):
        self.assertEqual(
            build_package.tree_sha256({"a.txt": b"abc"}),
            "1156a22439f5633a314a454a84cd2eac8bcdf0f9bbd6b05dee8e05c04eee1161",
        )

    def test_zip_is_deterministic_across_metadata_and_creation_order(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            first = root / "first"
            second = root / "second"
            first.mkdir()
            second.mkdir()
            (first / "z.txt").write_bytes(b"z")
            (first / "a.txt").write_bytes(b"a")
            (second / "a.txt").write_bytes(b"a")
            (second / "z.txt").write_bytes(b"z")
            os.utime(first / "a.txt", (1000000000, 1000000000))
            os.utime(second / "a.txt", (1700000000, 1700000000))
            os.chmod(second / "z.txt", 0o600)
            data_one, hash_one = build_package.build_archive(first)
            data_two, hash_two = build_package.build_archive(second)
            self.assertEqual(data_one, data_two)
            self.assertEqual(hash_one, hash_two)
            with zipfile.ZipFile(io.BytesIO(data_one)) as archive:
                self.assertEqual(archive.namelist(), ["a.txt", "z.txt"])
                self.assertTrue(all(info.date_time == (1980, 1, 1, 0, 0, 0)
                                    for info in archive.infolist()))

    def test_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "real.txt").write_text("data", encoding="utf-8")
            (root / "link.txt").symlink_to(root / "real.txt")
            with self.assertRaises(build_package.BuildError):
                build_package.build_archive(root)

    def test_check_mode_detects_drift_without_writing(self):
        with tempfile.TemporaryDirectory() as raw:
            output = Path(raw) / "plugin.zip"
            output.write_bytes(b"stale")
            args = ["--plugin", "dsh_fs_search", "--output", str(output), "--check"]
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(build_package.main(args), 1)
            self.assertEqual(output.read_bytes(), b"stale")

    def test_check_mode_accepts_current_archive(self):
        with tempfile.TemporaryDirectory() as raw:
            output = Path(raw) / "plugin.zip"
            data, _, _ = build_package.package_plugin("dsh_fs_search")
            output.write_bytes(data)
            args = ["--plugin", "dsh_fs_search", "--output", str(output), "--check"]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(build_package.main(args), 0)

    def test_manifest_drift_is_rejected(self):
        plugin, package = build_package.select_plugin(catalog_copy(), "dsh_fs_search")
        changed = copy.deepcopy(plugin)
        changed["version"] = "9.9.9"
        with self.assertRaises(build_package.BuildError):
            build_package.check_manifest(package, changed)


class ReleaseTests(unittest.TestCase):
    def test_local_release_refreshes_hashes_without_network(self):
        with tempfile.TemporaryDirectory() as raw:
            path = write_catalog(Path(raw), catalog_copy())
            data, tree_hash, _ = build_package.package_plugin("dsh_fs_search")
            before = catalog_copy()["store"]["catalog_revision"]
            catalog = release.update_catalog(path, "dsh_fs_search", data, tree_hash)
            self.assertEqual(catalog["store"]["catalog_revision"], before + 1)
            self.assertEqual(catalog["plugins"][0]["tree_sha256"], tree_hash)
            validate_catalog.validate_catalog(path)

    @mock.patch("release.subprocess.run")
    def test_upload_uses_gh_only_when_explicitly_called(self, run):
        run.return_value = mock.Mock(returncode=0)
        with tempfile.TemporaryDirectory() as raw:
            archive = Path(raw) / "plugin.zip"
            archive.write_bytes(b"zip")
            release.upload_release(catalog_copy()["plugins"][0], archive)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[0][:3], ["gh", "release", "view"])
        self.assertEqual(commands[1][:3], ["gh", "release", "upload"])
        self.assertIn("--repo", commands[1])
        self.assertIn("YYaa18/qmx-plugin-store", commands[1])


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / "packages" / "dsh_fs_search" / "runtime" / "stdio_host.py"
        spec = importlib.util.spec_from_file_location("dsh_stdio_host", path)
        cls.host = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.host)

    def test_glob_and_grep_contract(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "a.py").write_text("alpha\nTODO: fix\n", encoding="utf-8")
            (root / ".hidden.py").write_text("TODO: hidden\n", encoding="utf-8")
            (root / ".git").mkdir()
            (root / ".git" / "ignored.py").write_text("TODO: vcs\n", encoding="utf-8")
            globbed = self.host._glob({"pattern": "*.py", "path": str(root)})
            self.assertEqual(globbed["structured_value"]["paths"], [".hidden.py", "a.py"])
            grepped = self.host._grep({"pattern": "TODO", "path": str(root)})
            self.assertEqual(len(grepped["structured_value"]["matches"]), 2)
            self.assertIn("Line 2: TODO: fix", grepped["output"])

    def test_relative_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(ValueError):
                self.host._glob({"pattern": "*", "path": "."})

    def test_jsonrpc_unknown_method(self):
        request = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "unknown"}) + "\n"
        output = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(request)), contextlib.redirect_stdout(output):
            self.host.main()
        response = json.loads(output.getvalue())
        self.assertEqual(response["id"], 7)
        self.assertEqual(response["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
