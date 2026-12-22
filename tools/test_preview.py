"""Offline regression checks for the two local review archives."""
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import launch
import peer_checks
import preview
import verify


class PreviewTests(unittest.TestCase):
    def test_explicit_inventory(self):
        source = preview.collect(verify.ROOT, preview.SOURCE)
        self.assertTrue(set(verify.INPUTS).issubset(source))
        self.assertTrue(set(peer_checks.INPUTS).issubset(source))
        self.assertEqual(preview.sha(source["LICENSE"]), preview.SDK_LICENSE)
        self.assertEqual(preview.sha(source["notices/MCP-LICENSE"]), preview.MCP_LICENSE)
        self.assertEqual(preview.sha(source["notices/UNICODE-LICENSE"]), preview.UNICODE_LICENSE)
        self.assertTrue(all(not f.startswith(("build/", ".git/", "/")) and "node_modules" not in f
                            for f in source))
        self.assertEqual(preview.dependencies(source)["runtime_image"], launch.RUNTIME)

    def test_links_and_unsafe_paths(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "ok").write_text("hello")
            (root / "link").symlink_to(root / "ok")
            for names in [["link"], ["../ok"], ["./ok"], ["a//b"], ["/tmp/x"], ["ok", "ok"],
                          ["ok", "OK"], [r"a\b"], ["secret\n"]]:
                with self.subTest(names=names), self.assertRaises(ValueError):
                    preview.collect(root, names)
            (root / "other").hardlink_to(root / "ok")
            with self.assertRaises(ValueError):
                preview.collect(root, ["ok"])

    def test_no_extraction_of_unsafe_members(self):
        for name, kind in [("../file", tarfile.REGTYPE), ("/abs", tarfile.REGTYPE),
                           ("x", tarfile.SYMTYPE), ("x", tarfile.LNKTYPE),
                           ("x", tarfile.FIFOTYPE), ("x", tarfile.REGTYPE)]:
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as tar:
                member = tarfile.TarInfo(name)
                member.type = kind
                tar.addfile(member)
                tar.addfile(member)
            with self.subTest(name=name, kind=kind), self.assertRaises(ValueError):
                preview.read_tar(stream.getvalue())

    def test_reproducible_pack(self):
        files = {"bin/prism-stock": b"fixture", "NOTICE.md": b"notice"}
        data = preview.pack("linux-amd64", files)
        self.assertEqual(data, preview.pack("linux-amd64", dict(reversed(list(files.items())))))
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            self.assertEqual(len(tar.getnames()), 3)
            for member in tar:
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 0))
                self.assertEqual(member.mode, 0o755 if member.name.endswith(launch.BINARY) else 0o644)
        with self.assertRaises(ValueError):
            preview.pack("source", {"manifest.json": b"unexpected"})

    def test_both_reports_required(self):
        files = verify.snapshot()
        digest = "a" * 64
        proof = dict(verify.report_fields(files), executable_sha256=digest)
        peer = {"inputs": peer_checks.hashes(files), "result": peer_checks.expected("v22.0.0", digest)}
        with patch.object(preview, "collect") as read:
            read.return_value = {"build/evidence.json": preview.encoded(proof),
                                 "build/peer.json": preview.encoded(peer)}
            self.assertEqual(preview.reports(files)[0], digest)
            read.return_value["build/evidence.json"] = preview.encoded(dict(proof, stdio_cases=1))
            with self.assertRaises(ValueError):
                preview.reports(files)
            read.return_value["build/evidence.json"] = preview.encoded(proof)
            peer["result"]["sessions"][0]["executable_sha256"] = "b" * 64
            read.return_value["build/peer.json"] = preview.encoded(peer)
            with self.assertRaises(ValueError):
                preview.reports(files)

    def test_binary_and_notice_pins(self):
        for digest in ["b" * 64, preview.sha(b"binary")]:
            with self.assertRaises(ValueError):
                preview.assemble({}, {}, digest, {}, b"binary", {})

    def test_runtime_integrity(self):
        binary = b"synthetic"
        digest = preview.sha(binary)
        files = {launch.BINARY: binary, "evidence/verification.json": preview.encoded({"executable_sha256": digest}),
                 "evidence/peer.json": preview.encoded({"result": peer_checks.expected("v22.0.0", digest)})}
        archive = preview.read_tar(preview.pack("linux-amd64", files), compressed=True)
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name, data in archive.items():
                path = root / name.split("/", 1)[1]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.assertEqual(launch.checked_files(root), files)
            # Even a self-consistent manifest must bind both peer directions.
            peer = "evidence/peer.json"
            original = (root / "manifest.json").read_bytes()
            for change in ("missing", "mismatch"):
                data = json.loads(files[peer])
                if change == "missing":
                    data["result"].pop("reverse")
                else:
                    data["result"]["reverse"][1]["executable_sha256"] = "a" * 64
                body = preview.encoded(data)
                (root / peer).write_bytes(body)
                manifest = json.loads(original)
                manifest["files"][peer] = preview.sha(body)
                (root / "manifest.json").write_bytes(preview.encoded(manifest))
                with self.assertRaises(ValueError):
                    launch.checked_files(root)
            (root / peer).write_bytes(files[peer])
            (root / "manifest.json").write_bytes(original)
            (root / launch.BINARY).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                launch.checked_files(root)
            manifest = json.loads((root / "manifest.json").read_bytes())
            manifest["files"][launch.BINARY] = preview.sha(b"changed")
            (root / "manifest.json").write_bytes(preview.encoded(manifest))
            with self.assertRaisesRegex(ValueError, "evidence"):
                launch.checked_files(root)

    def test_isolation(self):
        cmd = launch.command(b"fixture")
        self.assertIn("--read-only", cmd)
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")
        self.assertEqual(cmd[cmd.index("--user") + 1], "1000:1000")
        self.assertEqual(cmd[cmd.index("--cap-drop") + 1], "ALL")
        self.assertNotIn("--mount", cmd)
        self.assertNotIn("-v", cmd)
        self.assertIn("--security-opt=no-new-privileges", cmd)
        self.assertRegex(launch.RUNTIME, r"@sha256:[0-9a-f]{64}$")
        self.assertTrue(cmd[-1].endswith("exec /tmp/stock --stdio"))
        alternate = launch.command(b"fixture", interactions=True)
        self.assertEqual(alternate[:-1], cmd[:-1])
        self.assertEqual(alternate[-1], cmd[-1] + "-interactions")


if __name__ == "__main__":
    unittest.main()
