"""HTTP boundary tests without Docker, live accounts or network access outside loopback."""
import asyncio
import io
import unittest

import aiohttp
from aiohttp import web

from . import wire
from .auth import Login, PRM, session
from .client import HTTPFailure, Remote
from .fixture import CLIENT, MIRROR, conformance_host, initial, issuer, request
from .server import serve
from .workers import Pool


class Frames(unittest.TestCase):
    def test_exact_json(self):
        for raw in (b'{"x":1,"x":2}', b'{"a":NaN}', b'{"x":"\xff"}', br'{"x":"\ud800"}',
                    b"{" * 2048, b'{}{}', b'[]', b'{"x":' + b"[" * 65 + b"]" * 65 + b"}"):
            with self.assertRaises(ValueError):
                wire.decode(raw)
        raw = b'{\r\n"x":9007199254740993.00001,"text":"a\\nb"}'
        self.assertIn(b"9007199254740993.00001", wire.line(raw))
        self.assertEqual(wire.decode(raw), wire.decode(wire.encode(wire.decode(raw))))
        exact = b"{}" + b" " * (wire.LIMIT - 2)
        self.assertEqual(wire.decode(exact), {})
        with self.assertRaises(ValueError):
            wire.decode(exact + b" ")

    def test_sentinel(self):
        for s in ("", "value", " padded ", "👀", "=?base64?literal?=", "\t", "a\r\nb"):
            self.assertEqual(wire.unheader(wire.header(s)), s)
            msg = request("resources/read", uri=s)
            wire.validate(msg, {}, wire.headers(msg, {}).items())
        with self.assertRaises(ValueError):
            wire.unheader("=?base64?!!?=")

    def test_bad_definitions(self):
        field = {"type": "string", "x-mcp-header": "Region"}
        bad = [field, {"items": field}, {"oneOf": [field]}, {"$defs": {"x": field}},
               {"properties": {"a": field, "b": {**field, "x-mcp-header": "region"}}},
               {"properties": {"a": {**field, "type": "number"}}}]
        bad += [{"properties": {"a": {**field, "x-mcp-header": k}}} for k in ("", "x:", "é", "x\n", 1)]
        for schema in bad:
            with self.assertRaises(ValueError):
                wire.annotations({"type": "object", **schema})
        msg = {"result": {"tools": [{"name": "bad", "inputSchema": bad[0]},
                                     {"name": "ok", "inputSchema": MIRROR}]}}
        remote = Remote("http://127.0.0.1:8000")
        self.assertTrue(remote.catalog(request("tools/list"), msg))
        self.assertEqual([x["name"] for x in msg["result"]["tools"]], ["ok"])
        self.assertNotIn("x-mcp-header", msg["result"]["tools"][0]["inputSchema"]["properties"]["sku"])
        self.assertIn("mcp-param-region", wire.headers(request(name="ok"), remote.plans))

    def test_custom_header_sentinel(self):
        for encoded, decoded in (("=?base64?SGVsbG8=?=", "Hello"), ("=?base64?QUJD?=", "ABC"),
                                 ("SGVsbG8=", "SGVsbG8="), ("=?base64?SGVsbG8=", "=?base64?SGVsbG8="),
                                 ("=?BASE64?QUJD?=", "=?BASE64?QUJD?=")):
            self.assertEqual(wire.unheader(encoded), decoded)
        self.assertEqual(wire.unheader("=?base64??="), "")
        with self.assertRaises(ValueError):
            wire.unheader("=?base64?=")
        for payload in ("SGVsbG8", "SGVs!!!bG8=", "QUJD=", "QUJD====", "SGVsbG9=", "/w=="):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                wire.unheader("=?base64?" + payload + "?=")

    def test_nested_mirrors(self):
        schema = {"type": "object", "properties": {"nested": {"properties": {
            name: {"type": kind, "x-mcp-header": name} for name, kind in
            [("a", "boolean"), ("b", "integer"), ("c", "string")]}}}}
        plans = {"stock.lookup": wire.annotations(schema)}
        for k in (0, wire.SAFE, -wire.SAFE):
            msg = request(arguments={"nested": {"a": False, "b": k, "c": None}})
            h = wire.headers(msg, plans)
            self.assertEqual(h["mcp-param-a"], "false")
            self.assertNotIn("mcp-param-c", h)
            h["mcp-param-b"] = f"{k}.0"
            wire.validate(msg, plans, h.items())
        for v in (wire.SAFE + 1, True, "2", -wire.SAFE - 1):
            with self.assertRaises(ValueError):
                wire.headers(request(arguments={"nested": {"b": v}}), plans)

    def test_correlation(self):
        for item in ({"id": "1", "result": {}}, {"id": True, "result": {}},
                     {"id": 1, "result": {}, "error": {}}, {"method": "tools/call"},
                     {"method": "notifications/progress", "params": {"progressToken": 1}}):
            with self.assertRaises(ValueError):
                wire.terminal({"jsonrpc": "2.0", **item}, request())

    def test_destination_policy(self):
        for base in ("http://localhost:9000", "http://127.0.0.1:80/extra", "http://0.0.0.0:99",
                     "http://user@127.0.0.1:44", "https://127.0.0.1:9000?target=a"):
            with self.assertRaises(ValueError):
                Remote(base)
        with self.assertRaises(ValueError):
            Remote("http://127.0.0.1:80", token="test")


class Boundary(unittest.IsolatedAsyncioTestCase):
    async def test_sse(self):
        class Content:
            async def iter_chunked(self, size):
                for chunk in chunks:
                    yield chunk
        chunks = [b": hi\r", b"\ndata: {\rdata:", b" }\n\ndata: {}\r\r"]
        self.assertEqual([d async for d in wire.events(Content())], [b"{\n}", b"{}"])
        for chunks in ([b"data: {}"], [b"data: {}\n"], [b"data: {}\n\n" * 257], [b"data: \xff\n\n"]):
            with self.assertRaises(ValueError):
                _ = [d async for d in wire.events(Content())]

    async def test_required_metadata_before_mirrors(self):
        pool = Pool(lambda _: self.fail("unexpected worker"))
        caps = "io.modelcontextprotocol/clientCapabilities"
        async with serve(pool) as base, session() as http:
            msg = request("server/discover", "007")
            fields = initial(msg)
            for params in (None, {}, {"_meta": []}, {"_meta": {caps: {}}},
                           {"_meta": {wire.VERSION: wire.REVISION}},
                           {"_meta": {wire.VERSION: wire.REVISION, caps: []}},
                           {"_meta": {wire.VERSION: 1, caps: {}}}):
                with self.subTest(params=params):
                    if params is None:
                        msg.pop("params")
                    else:
                        msg["params"] = params
                    async with http.post(base + "/mcp", headers=fields, data=wire.encode(msg)) as reply:
                        self.assertEqual(reply.status, 400)
                        frame = await reply.json()
                        self.assertEqual(frame["id"], "007")
                        self.assertEqual(frame["error"]["code"], -32602)
        self.assertEqual(pool.counts["started"], 0)

    async def test_custom_header_rejected_before_dispatch(self):
        pool = Pool(lambda _: self.fail("unexpected worker"))
        async with conformance_host(pool) as base, session() as http:
            msg = request(ident="007", name="test_custom_headers", arguments={"region": "ABC"})
            for value in (None, "other", "=?base64?QUJD=?=", "=?base64?QUJD====?=", "=?base64?QU!JD?="):
                with self.subTest(value=value):
                    fields = initial(msg)
                    if value is not None:
                        fields["Mcp-Param-Region"] = value
                    async with http.post(base + "/mcp", headers=fields, data=wire.encode(msg)) as reply:
                        self.assertEqual(reply.status, 400)
                        frame = await reply.json()
                        self.assertEqual(frame["id"], "007")
                        self.assertEqual(frame["error"]["code"], -32020)
        self.assertEqual(pool.counts["started"], 0)

    async def test_http_gate(self):
        pool = Pool(lambda _: self.fail("unexpected worker"))
        async with serve(pool, schemas={"stock.lookup": MIRROR}) as base, session() as http:
            url = base + "/mcp"
            msg = request(ident="007")
            h = dict(initial(msg), **{"mcp-param-region": "A17"})
            async def check(code, fields, data=None, expected=None):
                async with http.post(url, headers=fields, data=wire.encode(msg) if data is None else data) as r:
                    self.assertEqual(r.status, code)
                    if expected:
                        reply = await r.json()
                        self.assertEqual(reply["error"]["code"], expected)
                        self.assertEqual(reply["id"], "007")

            for key in ("mcp-method", "mcp-name", "mcp-protocol-version", "mcp-param-region"):
                await check(400, {k: v for k, v in h.items() if k != key}, expected=-32020)
                await check(400, {**h, key: "wrong"}, expected=-32020)
                with self.assertRaises(ValueError):
                    wire.validate(msg, {"stock.lookup": wire.annotations(MIRROR)}, [*h.items(), (key.upper(), h[key])])
                await check(400, [*h.items(), (key, h[key])], expected=-32020)
            await check(400, {**h, "Mcp-Param-Extra": "1"}, expected=-32020)
            await check(403, dict(h, Origin="null"))
            await check(403, dict(h, Host="example.invalid"))
            await check(406, dict(h, Accept="application/json, text/event-stream;q=0"))
            await check(415, {**h, "Content-Type": "text/plain"})
            await check(415, {**h, "Content-Encoding": "gzip"})
            await check(413, h, io.BytesIO(b" " * (wire.LIMIT + 1)))
            await check(400, h, b"{}{}")
            msg["params"]["_meta"][wire.VERSION] = "unknown"
            await check(400, {**h, "mcp-protocol-version": "unknown"}, expected=-32022)
            async with http.get(url) as r:
                self.assertEqual(r.status, 405)
            note = request("notifications/example", None)
            self.assertEqual([v async for v in Remote(base).exchange(wire.encode(note))], [])
        self.assertFalse(pool.live)

    async def test_protected(self):
        # Also test an untrusted CA. Ignore only the loopback reset from that failed handshake.
        loop = asyncio.get_running_loop()
        previous = loop.get_exception_handler()
        def expected_reset(loop, info):
            if isinstance(info.get('exception'), ConnectionResetError) and info.get('message', '').startswith('Error on transport creation'):
                return
            if previous:
                previous(loop, info)
            else:
                loop.default_exception_handler(info)
        loop.set_exception_handler(expected_reset)
        self.addCleanup(loop.set_exception_handler, previous)
        pool = Pool(lambda _: self.fail("unauthorized entry"))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy) as base, session() as http:
            mock.resource = base + "/mcp"
            with self.assertRaises(aiohttp.ClientSSLError):
                await http.get(base + PRM)
            await asyncio.sleep(.01)
            for status, token in [(401, None), (401, "bad"), (401, mock.sign(aud=mock.base)),
                                  (401, mock.sign(iss=base)), (401, mock.sign(sub="other")),
                                  (401, mock.sign(client_id="other")), (401, mock.sign(exp=1)),
                                  (403, mock.sign(scope="stock.other"))]:
                h = initial(request())
                if token:
                    h["Authorization"] = "Bearer " + token
                async with http.post(mock.resource, data=wire.encode(request()), headers=h, ssl=mock.trust) as r:
                    self.assertEqual(r.status, status)
                    self.assertIn(base + PRM, r.headers["WWW-Authenticate"])
            login = Login(base, mock.base, mock.trust, CLIENT, mock.callback)
            for field in ("state", "iss", "code"):
                redirect = await mock.consent(login)
                with self.assertRaises(ValueError):
                    await login.finish(redirect.replace(field + "=", field + "=x"))
                with self.assertRaises(ValueError):
                    await login.finish(redirect)
            mock.fallback = True
            token = await login.finish(await mock.consent(login))
            self.assertEqual(mock.policy.verify(["Bearer " + token], mock.resource)[0], 200)
        self.assertFalse(pool.live)


class PeerFailures(unittest.IsolatedAsyncioTestCase):
    async def test_untrusted_replies(self):
        sent = []
        app = web.Application()

        async def handler(req):
            sent.append(req.path)
            return response()

        app.router.add_post("/mcp", handler)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        client = Remote("http://127.0.0.1:" + str(runner.addresses[0][1]))
        cases = [
            lambda: web.Response(status=307, headers={"Location": "/mcp"}),
            lambda: web.Response(status=401),
            lambda: web.Response(status=503),
            lambda: web.Response(text=": hello\n\n", content_type="text/event-stream"),
            lambda: web.Response(text='data: {"jsonrpc":"2.0","id":1,"result":{}}', content_type="text/event-stream"),
            lambda: web.json_response({"jsonrpc": "2.0", "id": "1", "result": {}}),
            lambda: web.json_response({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
            lambda: web.Response(body=b" " * (wire.LIMIT + 1), content_type="application/json"),
        ]
        for response in cases:
            with self.assertRaises((HTTPFailure, ValueError)):
                _ = [r async for r in client.exchange(wire.encode(request()))]
        self.assertEqual(sent, ["/mcp"] * len(cases))

    async def test_single_owner(self):
        pool = Pool(lambda _: self.fail("unexpected worker"))
        async with serve(pool):
            with self.assertRaises(ValueError):
                async with serve(pool):
                    self.fail("shared worker pool")
