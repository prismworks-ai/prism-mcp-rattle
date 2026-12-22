"""Independent wire and lifecycle matrix for the isolated legacy profile."""
import sys
import unittest

from tools.remote import wire
from .legacy import Server, REVISION, INFO, select, response, error, Client


def message(method, **params):
    return {"jsonrpc": "2.0", "id": 8, "method": method, "params": params}


class Worker:
    def __init__(self):
        self.frames = []
        self.closed = False

    async def start(self):
        pass

    async def call(self, raw, request):
        self.frames.append(wire.decode(raw))
        yield b"", response(request["id"], {"resultType": "complete", "tools": [], "ttlMs": 1,
                                             "_meta": {"private": True}})

    async def close(self):
        self.closed = True


class Legacy(unittest.IsolatedAsyncioTestCase):
    async def test_lifecycle_and_boundaries(self):
        worker = Worker()
        server = Server(worker)
        ready = {"method": "notifications/initialized", "jsonrpc": "2.0"}
        listing = message("tools/list")
        await server.handle(ready)
        self.assertIn("error", await server.handle(listing))
        self.assertIn("error", await server.handle(message("initialize")))
        init = message("initialize", clientInfo=INFO, capabilities={}, protocolVersion=REVISION)
        self.assertEqual((await server.handle(init))["result"]["protocolVersion"], REVISION)
        self.assertIn("error", await server.handle(listing))
        await server.handle(ready)
        self.assertIn("error", await server.handle(init))
        self.assertIn("error", await server.handle(message("tasks/get")))
        self.assertIn("error", await server.handle(message("tools/call", task={"ttl": 1})))
        self.assertFalse(worker.frames)
        listing["params"]["_meta"] = {"untrusted": "drop"}
        self.assertEqual((await server.handle(listing)), response(8, {"tools": []}))
        self.assertNotIn("untrusted", worker.frames[0]["params"]["_meta"])
        await server.close()
        self.assertTrue(worker.closed)
        with self.assertRaises(ValueError):
            await server.handle(listing)

    async def test_selection(self):
        for code in (-32020, -32021, -32022):
            self.assertEqual(select(error("probe", code), status=400), wire.REVISION)
        for code in (-32600, -32601, -32602):
            self.assertEqual(select(error("probe", code)), REVISION)
        self.assertEqual(select(None, timeout=True), REVISION)
        self.assertEqual(select(None, status=404), REVISION)
        for code in (401, 403, 429, 500):
            with self.assertRaises(ValueError):
                select(error("probe", -32601), status=code)
        with self.assertRaises(ValueError):
            select(error(1, -32601))
        with self.assertRaises(ValueError):
            select(None, status=400, timeout=True)
        with self.assertRaises(ValueError):
            select(response("probe", {}))

    async def test_no_downgrade(self):
        class Peer(Worker):
            async def write(self, data):
                self.frames.append(wire.decode(data))
            async def receive(self):
                return wire.encode(error("probe", -32601))
        worker = Peer()
        client = Client(lambda: worker)
        with self.assertRaises(ValueError):
            await client.connect()
        self.assertTrue(worker.closed)
        self.assertEqual([x["method"] for x in worker.frames], ["server/discover"])
        with self.assertRaises(ValueError):
            await client.request("tools/call", name="example", arguments={})

    def test_isolation(self):
        import subprocess
        subprocess.run([sys.executable, "-S", "-c",
                        "import sys, tools.compat.legacy; "
                        "assert not {'tools.compat.tasks','sqlite3','aiohttp','jwt'} & set(sys.modules)"], check=True)
