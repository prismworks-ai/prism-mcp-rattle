"""Offline checks for evidence handling, source documentation and the Docker runner."""
import io
import json
import re
import subprocess
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import api_docs
import peer_checks
import protocol_cases
import client_cases
import server_cases
import verify
import wire_cases


class ToolChecks(unittest.TestCase):
    def setUp(self):
        self.files = verify.snapshot()
        self.source = self.files["src/stock.rt"].decode()
        self.demo = self.files["src/main.rt"].decode()

    def test_escape_and_contract(self):
        html = api_docs.render(self.source.replace("Decide", "<script>"), self.demo, "pending")
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("codepoints ≤ 32", html)
        self.assertIn("characters_of it.1.now", html)
        self.assertIn("decide_stock&lt;", html)
        self.assertEqual(html.count("<article "), 2)

    def test_docs_drift(self):
        for bad in (self.source.replace("# Errors", "# Notes"), self.source + "\npub fn second() {}",
                    self.source.replace("true, 3));", "true, 4));"),
                    self.source.replace("/// Resolve", "// Resolve"),
                    self.source.replace("pub fn decide_stock", "pub fn permits_stock"),
                    self.source.replace("ensures {", "{", 1)):
            with self.subTest(source=bad[:40]), self.assertRaises(ValueError):
                api_docs.extract(bad, self.demo)
        with self.assertRaises(ValueError):
            api_docs.extract(self.source, self.demo.replace("A17", "Z"))

    def test_catalog_reference(self):
        source = self.files["src/catalog.rt"].decode()
        demo = self.files["src/catalog_demo.rt"].decode()
        page = api_docs.render(self.source, self.demo, "pending", source.replace("ordered record", "<script>"), demo)
        self.assertEqual(page.count("<article "), 18)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Permit::invoke", page)
        self.assertIn("pub handler: fn", page)
        self.assertNotIn("checked_at", page)
        self.assertNotIn("prepare_decoded", page)
        for bad in (source + "\npub fn surprise() {}", source.replace("# Returns", "# Output"),
                    source.replace("/// An ordered", "// An ordered"), source.replace("/// Explicit host", "// Explicit host"),
                    source.replace("/// A JSON boolean", "// A JSON boolean"),
                    source.replace("pub fn names", "pub fn schemas")):
            with self.assertRaises(ValueError):
                api_docs.extract_catalog(bad, demo)
        with self.assertRaises(ValueError):
            api_docs.extract_catalog(source, demo.replace("permit.invoke(11)", "permit.invoke(10)"))

    def test_client_reference(self):
        page = api_docs.page_for(self.files)
        self.assertEqual(page.count("<article "), 102)
        for title in ("Registry::freeze", "Client::extension", "Client::drain_logs", "Driver::with_extensions", "Client::respond", "Client::listen", "interactions::Challenge", "Driver::publish",
                      "Driver::with_subscriptions", "Driver::with_interactions", "Client::fetch", "Client::invalidate", "client::Query", "client::Fetch", "Driver::with_paging",
                      "Driver::invalidate", "Client::request", "Driver::with_service", "Driver::with_content", "Service::new",
                      "primitives::Operation", "primitives::bindings", "primitives::expand", "primitives::Block"):
            self.assertIn(title, page)
        self.assertIn("testing::Expect", page)
        self.assertIn("testing::call", page)
        for title in ("Schema::compile", "Schema::with_resources", "Schema::validate_json", "Contract::compile", "Client::next_event", "Client::call_json", "client::Error"):
            self.assertIn(title, page)
        self.assertNotIn("pub(super) struct Pipes", page)
        for path, old in [("src/primitives.rt", b"/// # Arguments"),
                          ("src/primitive_demo.rt", b"let service = Service::new"),
                          ("src/interaction_tests.rt", b"let retry = client.respond"),
                          ("src/paging_tests.rt", b"let first = client.fetch"),
                          ("src/client.rt", b"/// # Arguments"),
                          ("src/client_tests.rt", b"let frame = client.take_frame()"),
                          ("src/client_demo.rt", b"let mut client = Client::stdio()")]:
            with self.assertRaises(ValueError):
                # Remove every copy of a shared example from the demo inventory.
                api_docs.page_for({**self.files, path: self.files[path].replace(old, b"changed"),
                    **({f"src/{name}.rt": self.files[f"src/{name}.rt"].replace(old, b"changed")
                        for name in ("primitive_demo", "paging_tests", "interaction_tests", "extension_tests")}
                        if path == "src/client_tests.rt" else {})})

    def test_client_observations(self):
        trace = ("--client-interactions ok\ninteraction-entry\nREAPED\n"
                 "--client ok\nentry 1 stock.lookup\nentry 5 stock.reserved\nprimitive read\nprimitive read\nprimitive prompt\nprimitive completion\nprimitive completion\nREAPED\n"
                 "--client-cancel ok\nREAPED\n--client-timeout ok\n"
                 "stock-handler-entry\nstock-handler-stopped\nREAPED\n"
                 "--client-eof ok\nREAPED\n--client-eof ok\nKILLED\n")
        self.assertEqual(client_cases.check(trace), 6)
        for missing in ("interaction-entry\n", "entry 5 stock.reserved\n", "primitive prompt\n", "stock-handler-stopped\n", "REAPED\n", "KILLED\n"):
            with self.assertRaises(ValueError):
                client_cases.check(trace.replace(missing, "", 1))

    def test_server_docs_and_drift(self):
        source = self.files["src/server.rt"].decode()
        sample = "\n".join(self.files[f"src/{name}.rt"].decode() for name in
                           ("server_demo", "primitive_demo", "paging_tests", "interaction_tests", "extension_tests"))
        page = api_docs.render(self.source, self.demo, "pending", self.files["src/catalog.rt"].decode(),
                               self.files["src/catalog_demo.rt"].decode(), source, sample)
        self.assertEqual(page.count("<article "), 36)
        self.assertIn("Driver::new", page)
        self.assertIn("Context::new", page)
        self.assertIn("Driver::serve_stdio", page)
        self.assertNotIn("pub(super) fn take", page)
        for bad in (source.replace("/// Connection settings", "// Connection settings"),
                    source + "\npub fn bypass() {}", source.replace("/// # Returns", "/// # Other"),
                    source.replace("/// Public strings", "// Public strings")):
            with self.assertRaises(ValueError):
                api_docs.extract_module(bad, sample, api_docs.SERVER_TYPES, api_docs.SERVER_CALLS)
        with self.assertRaises(ValueError):
            api_docs.extract_module(source, sample.replace("driver.shutdown();", "drop(driver);"),
                                    api_docs.SERVER_TYPES, api_docs.SERVER_CALLS)

    def test_stdio_oracle_separates_handler_and_reply(self):
        fixtures = self.files[verify.FIXTURES]
        cases = list(server_cases.cases(fixtures))
        text = ""
        for case in cases:
            text += "BEGIN\n" + "".join(json.dumps(r) + "\n" for r in case.replies) + "OBSERVE\n"
            text += case.observations()
        text += "FINISHED\n"
        self.assertEqual(server_cases.check(fixtures, text), 22)
        for bad in (text.replace("stock-handler-entry\n", "", 1), text.replace("OBSERVE\n", "OBSERVE\nstock-handler-entry\n", 1),
                    text.replace("entry 1 stock.reserved", "entry 1 stock.lookup", 1),
                    text.replace("stock-handler-stopped\n", ""), text.replace("BEGIN\n", "BEGIN\nnoise\n", 1),
                    text.replace('"id": "3"', '"id": 3', 1), text[:-1]):
            with self.assertRaises(ValueError):
                server_cases.check(fixtures, bad)

    def test_catalog_matches_stock_fixture(self):
        examples = json.loads(self.files[verify.FIXTURES])
        listing = next(e for e in examples if e["label"] == "list")
        tool, = listing["expected"]["result"]["tools"]
        demo = self.files["src/catalog_demo.rt"].decode()
        for key in ("input", "output"):
            value, = re.findall(rf'^pub\(super\) const {key.upper()}: &str = r#"(.*)"#;$', demo, re.M)
            self.assertEqual(json.loads(value), tool[key + "Schema"])

    def test_example_requires_exact_stdout_and_one_stderr_marker(self):
        stages = "extensions interactions pagination primitives client catalog server wire framing stock"
        lines = "".join(f"{name}: ok\n" for name in stages.split())
        marker = "stock-handler-entry\n"
        good = "build\nEXAMPLE\n" + lines + "MARKERS\n" + marker
        verify.check_example_output(good)
        for bad in (good.removesuffix(marker), good + marker, good + "unexpected\n",
                    good.replace("MARKERS\n", ""), good.replace("catalog: ok\n", ""),
                    good.replace("server: ok\n", marker + "server: ok\n"),
                    good.replace("catalog: ok\nserver: ok\n", "server: ok\ncatalog: ok\n")):
            with self.assertRaises(RuntimeError):
                verify.check_example_output(bad)

    def test_permit_check_requires_the_expected_move_error(self):
        demo = self.files["src/catalog_demo.rt"].decode()
        line = demo[:demo.index("let output = permit.invoke")].count("\n") + 1
        message = (f"error: this value may have been moved\n--> /tmp/work/src/catalog_demo.rt:{line + 1}:13\n"
                   f"let _ = permit.invoke(12);\nnote: the move is at /tmp/work/src/catalog_demo.rt:{line}:18\n"
                   "let output = permit.invoke(11).unwrap();\nfound 1 error\n")
        with patch.object(verify, "run") as run, patch("builtins.print"):
            run.return_value = subprocess.CompletedProcess([], 1, message)
            verify.check_single_use(self.files)
            self.assertIn(b"permit.invoke(12)", run.call_args.args[1]["src/catalog_demo.rt"])
            self.assertNotIn("permit.invoke(12)", demo)
            for code, log in [(1, "syntax error"), (1, message.replace("invoke(12)", "other()")),
                              (1, message.replace("catalog_demo", "other")), (0, message), (124, message)]:
                run.return_value = subprocess.CompletedProcess([], code, log)
                with self.assertRaises(RuntimeError):
                    verify.check_single_use(self.files)

    def test_controls_preserve_contract_and_docs(self):
        docs = api_docs.extract(self.source, self.demo)
        variants = set()
        for label, control in verify.CONTROLS.items():
            with self.subTest(label=label):
                changed = verify.mutate(self.source, control)
                self.assertNotEqual(self.source, changed)
                self.assertEqual(api_docs.extract(changed, self.demo), docs)
                self.assertNotIn(changed, variants)
                variants.add(changed)

    def test_ambiguous_guard(self):
        for value in ("false", "fields == 1 && fields == 1"):
            with self.assertRaises(ValueError):
                verify.mutate(self.source.replace("fields == 1", value), verify.CONTROLS["property_count"])

    def test_failure_classification(self):
        proof = "error: `stock-decide_stock` has goals that its tactic doesn't prove\ngoal returns\nfound 1 error\n"
        self.assertTrue(verify.rejected(subprocess.CompletedProcess([], 1, proof), "decide_stock"))
        for code, message in [(1, "syntax error"), (125, "pull failed"), (0, proof), (124, proof),
                              (1, proof.replace("goal returns", "goal panic")),
                              (1, proof.replace("decide_stock", "permits_stock")),
                              (1, proof.replace("1 error", "2 errors"))]:
            self.assertFalse(verify.rejected(subprocess.CompletedProcess([], code, message), "decide_stock"))

    def test_evidence_requires_complete_current_report(self):
        data = dict(verify.report_fields(self.files), executable_sha256="a" * 64)
        with patch.object(api_docs, "REPORT") as report:
            report.read_text.return_value = json.dumps(data)
            self.assertIn("checked locally", api_docs.evidence(self.files))
            for key in data:
                with self.subTest(key=key):
                    report.read_text.return_value = json.dumps(dict(data, **{key: None}))
                    self.assertIn("Stale", api_docs.evidence(self.files))
            for text in ("null", "[1]", "{", "{}"):
                report.read_text.return_value = text
                self.assertIn("Stale", api_docs.evidence(self.files))
            report.read_text.side_effect = FileNotFoundError
            self.assertIn("No local", api_docs.evidence(self.files))

    def test_peer_report_requires_both_modes_and_matching_binary(self):
        digest = "b" * 64
        report = dict(verify.report_fields(self.files), executable_sha256=digest)
        data = {"inputs": peer_checks.hashes(self.files), "result": peer_checks.expected("v22.0.0", digest)}
        client = json.loads((peer_checks.DIRECTORY / "package.json").read_text())
        self.assertEqual(client["devDependencies"][peer_checks.CLIENT], peer_checks.VERSION)
        self.assertEqual(client["devDependencies"][peer_checks.SERVER], peer_checks.VERSION)
        with patch.object(api_docs, "REPORT") as proof, patch.object(peer_checks, "REPORT") as peer:
            proof.read_text.return_value = json.dumps(report)
            peer.read_text.return_value = json.dumps(data)
            self.assertIn("passed both stdio modes", api_docs.evidence(self.files))
            self.assertFalse(peer_checks.current(self.files, "a" * 64))
            for mutation in ("missing", "swapped", "extra", "stale", "fallback", "unlocked"):
                bad = json.loads(json.dumps(data))
                sessions = bad["result"]["sessions"]
                if mutation == "missing":
                    sessions.pop()
                elif mutation == "swapped":
                    sessions[0]["observed"][0] = "entry 1 stock.reserved"
                elif mutation == "extra":
                    sessions[1]["observed"].append("entry 6 stock.lookup")
                elif mutation == "stale":
                    bad["inputs"].pop("tools/peer/package-lock.json")
                elif mutation == "fallback":
                    sessions[0]["sent"].insert(0, "initialize")
                else:
                    bad["result"]["version"] = "latest"
                peer.read_text.return_value = json.dumps(bad)
                self.assertIn("No matching TypeScript", api_docs.evidence(self.files))
            peer.read_text.return_value = "{"
            self.assertFalse(peer_checks.current(self.files, digest))

    def test_reverse_trace_disagreements(self):
        digest = "a" * 64
        data = json.loads(json.dumps(peer_checks.expected("v22.0.0", digest)))
        peer_checks.compare(data)
        for key, index, change in [
            ("outcomes", 0, "units 2"), ("outcomes", 3, "protocol -32601"),
            ("outcomes", 5, "tool-error"), ("observed", 0, "entry 3 stock.reserved"),
            ("primitives", 0, "tools/list"), ("handled", 0, "completion"),
            ("sent", 0, "initialize"), ("sent", 2, "tools/call"), ("sent", 4, "stock.lookup"),
        ]:
            bad = json.loads(json.dumps(data))
            bad["reverse"][1][key][index] = change
            with self.subTest(key=key, index=index), self.assertRaises(ValueError):
                peer_checks.compare(bad)
            self.assertFalse(peer_checks.matches(bad, digest))
        # Agreement between implementations alone must never bless a shared bug.
        for side in ("sessions", "reverse"):
            data[side][0]["outcomes"][0] = "units 99"
        peer_checks.compare(data)
        self.assertFalse(peer_checks.matches(data, digest))

    def test_missing_or_unpinned_server_fails(self):
        digest = "a" * 64
        data = peer_checks.expected("v22.0.0", digest)
        self.assertFalse(peer_checks.matches(dict(data, server="custom"), digest))
        self.assertFalse(peer_checks.matches(dict(data, reverse=[]), digest))
        data["reverse"][0]["executable_sha256"] = "b" * 64
        self.assertFalse(peer_checks.matches(data, digest))

    def test_reverse_child_reaped_on_failure(self):
        with patch.object(subprocess, "Popen") as start:
            child = start.return_value
            child.poll.return_value = None
            with self.assertRaises(TimeoutError):
                with peer_checks.child(["node"]):
                    raise TimeoutError()
            child.kill.assert_called_once()
            child.wait.assert_called_once()
            child.stdin.close.assert_called_once()
            child.stdout.close.assert_called_once()

    def test_failed_peer_run_removes_stale_evidence(self):
        with TemporaryDirectory() as directory, patch.object(subprocess, "run", side_effect=OSError("missing node")):
            report = Path(directory) / "peer.json"
            report.write_text("previous")
            with patch.object(peer_checks, "REPORT", report), self.assertRaises(OSError):
                peer_checks.run()
            self.assertFalse(report.exists())

    def test_each_input_invalidates_report(self):
        data = dict(verify.report_fields(self.files), executable_sha256="0" * 64)
        with patch.object(api_docs, "REPORT") as report:
            report.read_text.return_value = json.dumps(data)
            for key in self.files:
                files = dict(self.files)
                files[key] += b" "
                self.assertIn("Stale", api_docs.evidence(files))

    def test_no_host_mount_or_extra_files(self):
        files = dict(self.files, private=b"do not copy")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"ok\n")) as run:
            self.assertEqual(verify.run(verify.COMPILE, files).stdout, "ok\n")
        cmd = run.call_args.args[0]
        self.assertIn("-i", cmd)
        self.assertNotIn("-v", cmd)
        self.assertNotIn("--mount", cmd)
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")
        self.assertIn("--proved", cmd[-1])
        self.assertGreater(run.call_args.kwargs["timeout"], 0)
        payload = run.call_args.kwargs["input"]
        self.assertEqual(payload, verify.archive(self.files))
        with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
            self.assertEqual(archive.getnames(), list(verify.SOURCES))
            for member in archive:
                self.assertTrue(member.isfile())
                self.assertEqual(archive.extractfile(member).read(), self.files[member.name])

    def test_probe_archive_has_only_synthetic_cases_and_compiler_inputs(self):
        payload = verify.archive(self.files, probe=True)
        with tarfile.open(fileobj=io.BytesIO(payload)) as bundle:
            self.assertEqual(bundle.getnames(), [*verify.SOURCES, "draft.txt", "cases.jsonl", "server.txt", "protocol.txt"])
            self.assertEqual(bundle.extractfile("server.txt").read(), server_cases.payload(self.files[verify.FIXTURES]))
            raw = self.files[verify.draft_cases.FIXTURE]
            draft, labels = verify.draft_cases.payload(raw)
            self.assertEqual(len(labels), 1518)
            self.assertEqual(draft, bundle.extractfile("draft.txt").read())
            verdicts = "\n".join(str(valid).lower() for _, valid in labels)
            self.assertEqual(verify.draft_cases.check(raw, verdicts), len(labels))
            for invalid in ("", verdicts + "\ntrue", verdicts.replace("false", "error", 1)):
                with self.assertRaises(ValueError):
                    verify.draft_cases.check(raw, invalid)
            with self.assertRaises(ValueError):
                verify.draft_cases.payload(raw[:-1])
            actual = bundle.extractfile("cases.jsonl").read()
            self.assertEqual(actual, wire_cases.payload(self.files[verify.FIXTURES]))
            self.assertEqual(len(actual.split(b"\n")) - 1, 72)
            protocol = bundle.extractfile("protocol.txt").read()
            self.assertEqual(protocol, protocol_cases.payload(self.files[verify.FIXTURES]))
            self.assertEqual(protocol.count(b"\n"), 220)

    def test_reply_comparison_keeps_id_types_and_rejects_duplicate_fields(self):
        message = protocol_cases.message
        self.assertEqual(message('{"id":7,"error":{"code":-32600}}'),
                         message('{"error":{"code":-32600},"id":7}'))
        self.assertNotEqual(message('{"id":7}'), message('{"id":"7"}'))
        self.assertNotEqual(message('{"id":-0}'), message('{"id":0}'))
        self.assertNotEqual(message('{"id":9007199254740992}'), message('{"id":9007199254740993}'))
        with self.assertRaises(ValueError):
            message(r'{"error":{"code":1,"\u0063ode":2}}')

    def test_protocol_oracle_detects_trace_path_reply_and_admission_drift(self):
        fixtures = self.files[verify.FIXTURES]
        rows = list(protocol_cases.cases(fixtures))
        expected = "".join(f"op-{i}\t{case.rule}\t{case.path}\t{case.reply}\n"
                           for i, case in enumerate(rows, 1))
        self.assertEqual(protocol_cases.check(fixtures, expected), 220)
        for change in [
            expected.replace("op-1\t", "op-2\t", 1),
            expected.replace("/params/name", "/params/wrong", 1),
            expected.replace("stock_denied", "stock_admitted", 1),
            expected.replace("notification\t\t-", "notification\t\t{}", 1),
            expected.replace('"id":-0', '"id":0', 1),
            expected.replace("Method not found", "private.method", 1),
            expected.replace("complete\t", "input_required\t", 1),
            expected + "extra\n", expected.split("\n", 1)[1],
        ]:
            with self.assertRaises(ValueError):
                protocol_cases.check(fixtures, change)

    def test_peer_error_map_matches_pinned_inventory(self):
        schema = verify.ROOT / "docs/schema/inventory.json"
        codes = {error["code"] for error in json.loads(schema.read_bytes())["errors"]}
        observed = set()
        for case in protocol_cases.cases(self.files[verify.FIXTURES]):
            if case.source.startswith("C\t") and case.rule.startswith("peer_") and case.rule != "peer_other":
                observed.add(json.loads(case.source.split("\t", 2)[2])["error"]["code"])
        self.assertEqual(observed, codes)

    def test_json_oracle_rejects_rounding_type_changes_and_incomplete_runs(self):
        fixtures = self.files[verify.FIXTURES]
        rows = [kind if kind.startswith("Rejected") else kind + "\t" + line
                for line, kind in wire_cases.cases(fixtures)]
        output = "\n".join(rows) + "\n"
        self.assertEqual(wire_cases.check(fixtures, output), 72)
        for changed in [output.replace('9007199254740993', '9007199254740992'),
                        output.replace('1.000e+42', '1e42'), output.replace('"id":"3"', '"id":3'),
                        output.replace("Notification\t", "Request\t"),
                        output.replace("DuplicateKey\t11", "DuplicateKey\t10"),
                        output.split("\n", 1)[1], output + "extra\n"]:
            with self.assertRaises(ValueError):
                wire_cases.check(fixtures, changed)
        self.assertNotEqual(wire_cases.decoded("1"), wire_cases.decoded("true"))
        self.assertNotEqual(wire_cases.decoded("1"), wire_cases.decoded("1.0"))
        with self.assertRaises(ValueError):
            wire_cases.decoded("NaN")

    def test_schema_and_descriptor_must_match(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            for key, payload in self.files.items():
                target = root / key
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_bytes(payload)
            with patch.object(verify, "ROOT", root):
                schema = root / "docs/schema/schema.json"
                schema.write_bytes(b"edited input")
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    verify.snapshot()
                schema.write_bytes(self.files["docs/schema/schema.json"])
                (root / "src/wire.rt").write_bytes(b"stale")
                with self.assertRaisesRegex(ValueError, "different source"):
                    verify.snapshot()
                (root / "docs/schema/schema.ts").write_bytes(b"edited input")
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    verify.snapshot()

    def test_symlink_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "src").symlink_to(verify.ROOT / "src")
            with patch.object(verify, "ROOT", root), self.assertRaises(ValueError):
                verify.snapshot()

    def test_failure_removes_previous_report(self):
        with TemporaryDirectory() as directory, patch("builtins.print"), patch.object(verify, "run") as run:
            path = Path(directory) / "evidence.json"
            path.write_text("previous")
            run.return_value = subprocess.CompletedProcess([], 1, "compile failed")
            with patch.object(verify, "REPORT", path), self.assertRaises(RuntimeError):
                verify.verify()
            self.assertFalse(path.exists())

    def test_inputs_must_stay_fixed(self):
        with TemporaryDirectory() as directory, patch("builtins.print"), patch.object(verify, "example"), \
                patch.object(verify, "check_single_use"), patch.object(verify, "run", return_value=subprocess.CompletedProcess([], 0, "ok")), patch.object(verify, "rejected", return_value=True), \
                patch.object(verify, "snapshot", side_effect=[self.files, {}]):
            path = Path(directory) / "evidence.json"
            with patch.object(verify, "REPORT", path), self.assertRaisesRegex(RuntimeError, "Inputs changed"):
                verify.verify()
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
