"""Task conformance and failure tests using temporary, host-owned SQLite files."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.remote import wire
from .store import Store, Missing, Conflict
from .tasks import CAPS, ID, Tasks, NAMES

TOOL = "stock.lookup"
GOOD = {"name": TOOL, "arguments": {"sku": "A17"}}
OUTPUT = {"resultType": "complete", "content": [{"type": "text", "text": "seven"}]}


def request(method, **params):
    params["_meta"] = {wire.VERSION: wire.REVISION, CAPS: {"extensions": {ID: {}}, "elicitation": {"form": {}}}}
    return {"jsonrpc": "2.0", "id": "test", "method": method, "params": params}


class Durable(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = 1800000000000
        self.path = Path(temp.name).resolve() / "jobs.db"
        self.store = self.open()
        self.host = Tasks(self.store, "a", [TOOL], lambda *_: True)
        self.key = self.host.handle(request("tools/call", **GOOD))["result"]["taskId"]

    def open(self):
        return Store(self.path, now=lambda: self.now, capacity=2)

    def test_creation_and_restart(self):
        store = self.open()
        self.assertEqual(store.get("a", self.key)["status"], "working")
        self.assertEqual(store.pending("a"), [(self.key, "queued", 0)])
        c = store.claim("a", self.key)
        self.assertEqual(c.operation["arguments"], GOOD["arguments"])
        current = self.open()
        self.assertEqual(current.pending("a"), [(self.key, "running", 1)])
        with self.assertRaises(Conflict):
            current.claim("a", self.key)
        current.reconcile("a", self.key, 1, result=OUTPUT)
        self.assertEqual(store.get("a", self.key)["result"], OUTPUT)
        self.assertFalse(store.active(c))
        with self.assertRaises(Conflict):
            current.reconcile("a", self.key, 1, result=OUTPUT)

    def test_competing_workers(self):
        other = self.open()
        def attempt(store):
            try:
                return store.claim("a", self.key)
            except Conflict:
                return None
        with ThreadPoolExecutor(2) as pool:
            claims = [c for c in pool.map(attempt, [self.store, other]) if c]
        self.assertEqual(len(claims), 1)
        other.cancel("a", self.key)
        with self.assertRaises(Conflict):
            self.store.complete(claims[0], OUTPUT)
        self.assertEqual(self.store.get("a", self.key)["status"], "cancelled")

    def test_owner_policy_and_expiry(self):
        foreign = Tasks(self.store, "b", [TOOL], lambda *_: True)
        denied = Tasks(self.store, "a", [TOOL], lambda *_: False)
        for host in (foreign, denied):
            for m in NAMES:
                msg = request(m, taskId=self.key)
                if m == "tasks/update":
                    msg["params"]["inputResponses"] = {"x": {}}
                self.assertEqual(host.handle(msg)["error"]["code"], -32602)
        self.assertEqual(self.store.pending("b"), [])
        c = self.store.claim("a", self.key)
        self.now += 60000
        self.assertFalse(self.store.active(c))
        with self.assertRaises(Missing):
            self.store.complete(c, OUTPUT)
        self.assertEqual(self.host.handle(request("tasks/get", taskId=self.key))["error"]["code"], -32602)

    def test_business_and_protocol_failures(self):
        self.store.complete(self.store.claim("a", self.key), dict(OUTPUT, isError=True))
        self.store.cancel("a", self.key)
        self.assertEqual(self.store.get("a", self.key)["status"], "completed")
        key = self.store.create("a", GOOD, 1000)["taskId"]
        with self.assertRaises(OverflowError):
            self.store.create("a", GOOD, 1000)
        claim = self.store.claim("a", key)
        self.store.fail(claim, {"code": -32602, "message": "Unavailable."})
        self.assertEqual(self.store.get("a", key)["status"], "failed")

    def test_capability_is_per_request(self):
        for method in [*NAMES, "tools/call", "subscriptions/listen"]:
            msg = request(method, notifications={"taskIds": [self.key]})
            msg["params"]["_meta"][CAPS] = {}
            if method == "tools/call":
                self.assertIsNone(self.host.handle(msg))
            else:
                self.assertEqual(self.host.handle(msg)["error"]["code"], -32021)
        out = {}
        self.host.advertise({"capabilities": out})
        self.assertEqual(out, {"extensions": {ID: {}}})
        msg = request("tools/call", **GOOD)
        msg["params"]["_meta"][CAPS]["extensions"][ID] = {"revision": "unknown"}
        self.assertIsNone(self.host.handle(msg))
        self.assertIsNone(self.host.handle(request("tasks/list")))

    def test_confirmation_is_single_use(self):
        self.store.confirm(self.store.claim("a", self.key), "Proceed?")
        field, = self.open().get("a", self.key)["inputRequests"]
        reply = {"action": "accept", "content": {"confirm": True}}
        def update(key, value):
            return self.host.handle(request("tasks/update", taskId=self.key, inputResponses={key: value}))
        update("unknown", reply)
        self.assertEqual(self.store.get("a", self.key)["status"], "input_required")
        self.assertIn("error", update(field, {"action": "accept", "content": {"confirm": 1}}))
        self.assertEqual(update(field, reply)["result"], {"resultType": "complete"})
        update(field, {"action": "cancel"})
        self.assertTrue(self.store.claim("a", self.key).approved)

    def test_credential_expiry_and_decline(self):
        other = self.host.handle(request("tools/call", **GOOD), (self.now + 5000) / 1000)["result"]
        self.assertEqual(other["ttlMs"], 5000)
        self.now += 5000
        with self.assertRaises(Missing):
            self.store.get("a", other["taskId"])
        c = self.store.claim("a", self.key)
        self.store.confirm(c, "Approve?")
        k, = self.store.get("a", self.key)["inputRequests"]
        self.store.update("a", self.key, {k: {"action": "decline"}})
        self.assertEqual(self.store.get("a", self.key)["status"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.claim("a", self.key)

    def test_task_routing_headers(self):
        for method in NAMES:
            msg = request(method, taskId=self.key)
            headers = wire.headers(msg, {}, NAMES)
            self.assertEqual(headers["mcp-name"], self.key)
            wire.validate(msg, {}, headers.items(), NAMES)
            headers["mcp-name"] = "foreign"
            with self.assertRaises(ValueError):
                wire.validate(msg, {}, headers.items(), NAMES)
