"""Offline checks for scaffolding, contracts, entry observations and isolation."""
import io
import json
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import kit
import definitions
import dev
import runner
import verify


class StarterChecks(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / "App with spaces"
        kit.scaffold(self.root)
        self.tools = self.root / "tools"
        self.single = self.tools / "stock.lookup.json"

    def test_scaffold_no_overwrite(self):
        self.single.write_text("custom")
        with self.assertRaises(FileExistsError):
            kit.scaffold(self.root)
        self.assertEqual(self.single.read_text(), "custom")
        self.assertEqual((self.root / "LICENSE").read_bytes(), (kit.ROOT / "LICENSE").read_bytes())
        self.assertTrue((self.root / "notices/MCP-LICENSE").is_file())
        self.assertTrue((self.root / "notices/UNICODE-LICENSE").is_file())
        self.assertFalse((self.root / ".git").exists())
        self.assertFalse((self.root / "build").exists())

    def test_inventory(self):
        root = self.root
        self.assertEqual(runner.pin(root), verify.PIN)
        generated = definitions.generate(definitions.load(self.tools))
        (root / ".env").write_text("private")
        (root / "src/other.rt").write_text("private")
        data = runner.archive(root, generated)
        self.assertNotIn(b"src/other.rt", data)
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            paths = set(tar.getnames())
            self.assertIn("proofs/Lib.antt", paths)
            self.assertNotIn(".env", paths)
            self.assertEqual(tar.extractfile("src/definitions.rt").read(), generated)
            for module in runner.SDK:
                if module == "lib":
                    continue
                path = f"src/{module}.rt"
                self.assertEqual(tar.extractfile(path).read(), (kit.ROOT / path).read_bytes())
        self.assertEqual(data, runner.archive(root, generated))

    def test_stock_schema_matches_fixture(self):
        stock = definitions.read(self.single)
        fixtures = json.loads((kit.ROOT / verify.FIXTURES).read_text())
        listing = next(row["expected"]["result"] for row in fixtures if row["label"] == "list")
        item, = listing["tools"]
        for key in ("name", "inputSchema", "outputSchema"):
            self.assertEqual(stock[key], item[key])
        self.assertEqual(definitions.example(stock)["arguments"], {"sku": "A17"})

    def test_second_definition(self):
        definitions.add(self.root, "stock.reserved", "B42", 2)
        tools = definitions.load(self.tools)
        self.assertEqual([t["key"] for t in tools], [7, 8])
        self.assertIn(b"fn handle_8", definitions.generate(tools))
        self.assertEqual(dev.review(tools)[1]["proof"], "unproved")
        with self.assertRaises(ValueError):
            definitions.add(self.root, "stock.reserved", "A17", 1)
        self.assertEqual(tools, definitions.load(self.tools))

    def test_contract_change_updates_example_and_obligations(self):
        tools = definitions.load(self.tools)
        before = dev.review(tools)[0]["definitionSha256"]
        first = definitions.generate(tools)
        tools[0].update(allowedSku="X1", units=3)
        tools[0]["inputSchema"]["properties"]["sku"]["maxLength"] = 2
        after = dev.review(tools)[0]
        self.assertNotEqual(before, after["definitionSha256"])
        self.assertNotEqual(first, definitions.generate(tools))
        self.assertEqual(after["output"], {"units": 3})
        self.assertNotEqual(after["denied"], after["arguments"])

    def test_manifest_validation(self):
        original = self.single.read_bytes()
        for key, value in [("units", True), ("units", -1), ("key", 0), ("key", 2**53),
                           ("policy", "bad/name"), ("name", '../escape'), ("name", 'a"'),
                           ("allowedSku", 'a"#'), ("allowedSku", "x" * 33), ("extra", 1)]:
            self.single.write_text(json.dumps({**json.loads(original), key: value}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                definitions.load(self.tools)
        self.single.write_text('{"name":"a","name":"b"}')
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            definitions.load(self.tools)
        self.single.write_bytes(original)
        (self.tools / "copy.json").write_bytes(original)
        with self.assertRaisesRegex(ValueError, "duplicate tool"):
            definitions.load(self.tools)

    def test_unsupported_constraint(self):
        tool = definitions.read(self.single)
        tool["inputSchema"]["properties"]["sku"]["pattern"] = "value-never-logged"
        self.single.write_text(json.dumps(tool))
        with self.assertRaisesRegex(ValueError, "unsupported rule 'pattern'") as failure:
            definitions.load(self.tools)
        self.assertNotIn("value-never-logged", str(failure.exception))

    def test_symlinks_and_traversal(self):
        with self.assertRaises(ValueError):
            definitions.add(self.root, "../escape", "A", 0)
        self.assertFalse((self.root / "escape.json").exists())
        linked = self.tools / "alias.json"
        linked.symlink_to(self.single)
        with self.assertRaises(ValueError):
            definitions.load(self.tools)
        linked.unlink()
        (self.root / "build").symlink_to(self.tools)
        with self.assertRaises(ValueError):
            runner.build(self.root, verify.PIN, b"example")

    def test_cache_key_and_integrity(self):
        with patch.object(runner.subprocess, "run") as call, patch("builtins.print"):
            call.return_value = subprocess.CompletedProcess([], 0, b"\x7fELFexample")
            for source in [b"first", b"first", b"changed"]:
                runner.build(self.root, verify.PIN, source)
            self.assertEqual(call.call_count, 2)
            (self.root / "build/app").write_bytes(b"corrupt")
            runner.build(self.root, verify.PIN, b"changed")
            self.assertEqual(call.call_count, 3)
            (self.root / "src/app.rt").write_text("changed")
            runner.build(self.root, verify.PIN, b"changed")
            self.assertEqual(call.call_count, 4)

    def test_entry_checks(self):
        tools = definitions.load(self.tools)
        dev.check_entries(b"entry 7 1\n", tools)
        dev.check_entries(b"entry 7 3\n", tools, True)
        for log in (b"", b"entry 7 2\n", b"entry 7 1\nentry 7 2\n", b"entry 8 1\n"):
            with self.assertRaises(ValueError):
                dev.check_entries(log, tools)

    def test_doctor_rejects_missing_engine(self):
        with patch("builtins.print"), patch.object(runner.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "Docker CLI"):
                runner.doctor(self.root)
        with patch("builtins.print"), patch.object(runner.shutil, "which", return_value="docker"), \
             patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaisesRegex(ValueError, "Docker unreachable"):
                runner.doctor(self.root)

    def test_container_isolation(self):
        command = runner.command(verify.PIN, b"example", "exec /tmp/app --test")
        for flag, value in [("--platform", "linux/amd64"), ("--network", "none"), ("--cap-drop", "ALL"),
                            ("--user", "1000:1000")]:
            self.assertEqual(command[command.index(flag)+1], value)
        self.assertIn("--read-only", command)
        self.assertNotIn("-v", command)
        self.assertNotIn("--mount", command)


if __name__ == "__main__":
    unittest.main()
