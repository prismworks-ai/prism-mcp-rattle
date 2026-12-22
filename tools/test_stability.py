"""Offline negative controls for the API, coverage and optional evidence checks."""
import unittest

import preview
import stability
import verify


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = preview.collect(verify.ROOT, preview.SOURCE)

    def test_surface(self):
        self.assertEqual(stability.review(self.source, preview.VERSION), 102)
        old = {"before": "1", "same": "1", "altered": "1"}
        new = {"after": "1", "same": "1", "altered": "2"}
        self.assertEqual(stability.delta(old, new),
                         {"added": ["after"], "removed": ["before"], "changed": ["altered"]})

    def test_drift(self):
        for path, left, right in (
            ("src/client.rt", b"Extension(String),", b"Extension(u64),"),
            ("src/catalog.rt", b"pub tenant: u64,", b"pub tenant: usize,"),
            ("src/client.rt", b"pub fn drain_logs", b"pub fn take_logs"),
            ("src/stock.rt", b"0 < codepoints", b"1 < codepoints"),
            ("docs/schema/inventory.json", b'"request"', b'"notification"'),
            ("docs/stability.md", b"| `tools/list`", b"| `tools/call`"),
            ("docs/stability.md", b"| `tools/list`", b"| `other/list`"),
            ("docs/api-review.json", b'"candidate": "', b'"candidate": "changed-'),
        ):
            with self.subTest(path=path, left=left):
                self.assertIn(left, self.source[path])
                changed = {**self.source, path: self.source[path].replace(left, right, 1)}
                with self.assertRaises(ValueError):
                    stability.review(changed, preview.VERSION)

    def test_documentation_is_not_a_signature(self):
        path = "src/interactions.rt"
        changed = self.source[path].replace(b"/// Deprecated", b"/// Optional")
        self.assertNotEqual(changed, self.source[path])
        self.assertEqual(stability.review({**self.source, path: changed}, preview.VERSION), 102)

    def test_archive_digest_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            stability.baseline(verify.ROOT / "docs/api-review.json", "0" * 64)

    def test_bad_optional_binding(self):
        fake = dict(executable_sha256="a" * 64, inputs={})
        for digest in ["a" * 64, "b" * 64]:
            with self.assertRaisesRegex(ValueError, "Stale optional"):
                stability.optional(self.source, digest, fake, fake)


if __name__ == "__main__":
    unittest.main()
