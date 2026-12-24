"""Loopback HTTP edge. Only validated JSON crosses into the Rattle worker."""
import asyncio
import math
import socket
import ssl
import time
from contextlib import asynccontextmanager

from aiohttp import web

from . import wire
from .auth import PRM, SCOPE, body, origin
from .workers import Busy, Stale

NO_STORE = {"Cache-Control": "no-store"}


def fault(code, ident=None, status=400, data=None):
    labels = {-32700: "Parse error", -32600: "Invalid request", -32602: "Invalid parameters",
              -32020: "Header mismatch", -32022: "Unsupported protocol version", -32000: "Unavailable"}
    error = {"code": code, "message": labels[code]}
    if data:
        error["data"] = data
    msg = {"jsonrpc": "2.0", "error": error}
    if type(ident) in (str, int):
        msg["id"] = ident
    return web.Response(body=wire.encode(msg), content_type="application/json", headers=NO_STORE, status=status)


def status(msg):
    return {-32601: 404, -32600: 400, -32700: 400, -32020: 400, -32021: 400,
            -32022: 400}.get(msg.get("error", {}).get("code"), 200)


def acceptable(value):
    kinds = set()
    for entry in value.lower().split(","):
        media, *args = entry.split(";")
        weights = [float(a.strip()[2:]) for a in args if a.strip().startswith("q=")]
        if not weights or (len(weights) == 1 and 0 < weights[0] <= 1):
            kinds.add(media.strip())
    return {"text/event-stream", "application/json"} <= kinds


class Edge:
    def __init__(self, base, pool, policy=None, schemas=None, tasks=None):
        self.base = origin(base, plain=policy is None)
        self.pool, self.policy = pool, policy
        if tasks is not None:
            wire.require(policy is not None and tasks.owner == policy.subject)
        self.tasks = tasks
        self.schemas = wire.decode(wire.encode(schemas or {}))
        self.plans = {name: wire.annotations(schema) for name, schema in self.schemas.items()}
        self.reading = 0

    async def dispatch(self, req):
        h = req.headers
        if (h.getall("Host", []) != [self.base.split("//")[1]] or
                h.getall("Origin", []) not in ([], [self.base])):
            return web.Response(status=403)
        if req.raw_path == PRM and self.policy and req.method == "GET":
            return web.json_response(self.policy.metadata(self.base + "/mcp"), headers=NO_STORE)
        if req.raw_path != "/mcp":
            return web.Response(status=404)
        if req.method != "POST":
            return web.Response(status=405, headers={"Allow": "POST"})
        if sum(len(k) + len(v) for k, v in req.raw_headers) > 32768:
            return web.Response(status=431)
        auth = h.getall("Authorization", [])
        expiry = math.inf
        if self.policy:
            code, expiry = self.policy.verify(auth, self.base + "/mcp")
            if code != 200:
                challenge = f'Bearer resource_metadata="{self.base}{PRM}", scope="{SCOPE}"'
                if code == 403:
                    challenge += ', error="insufficient_scope"'
                elif auth:
                    challenge += ', error="invalid_token"'
                return web.Response(status=code, headers={**NO_STORE, "WWW-Authenticate": challenge})
        elif auth:
            return web.Response(status=403)
        if (len(h.getall("Content-Type", [])) != 1 or req.content_type != "application/json" or
                (req.charset or "utf-8").lower() != "utf-8" or "Content-Encoding" in h):
            return web.Response(status=415)
        if (req.content_length or 0) > wire.LIMIT:
            return web.Response(status=413)
        try:
            if not acceptable(",".join(h.getall("Accept", []))):
                return web.Response(status=406)
        except ValueError:
            return web.Response(status=406)
        if self.reading >= 8 or self.pool.draining:
            return web.Response(status=503)
        self.reading += 1
        try:
            async with asyncio.timeout(5):
                raw = await body(req, wire.LIMIT)
        except TimeoutError:
            return web.Response(status=408)
        except ValueError:
            return web.Response(status=413)
        finally:
            self.reading -= 1
        try:
            msg = wire.decode(raw)
        except ValueError:
            return fault(-32700)
        ident = msg.get("id")
        if (msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str) or
                "result" in msg or "error" in msg or ("id" in msg and type(ident) not in (str, int))):
            return fault(-32600, ident)
        if type(ident) is int and len(str(ident)) > 256:
            return fault(-32600)
        if isinstance(ident, str) and len(ident.encode()) > 4096:
            return fault(-32600)
        # Required body fields take precedence over comparing mirrored headers.
        # Notifications have their own metadata rules.
        if "id" in msg:
            params = msg.get("params")
            meta = params.get("_meta") if isinstance(params, dict) else None
            if (not isinstance(meta, dict) or not isinstance(meta.get(wire.VERSION), str)
                    or not isinstance(meta.get("io.modelcontextprotocol/clientCapabilities"), dict)):
                return fault(-32602, ident)
        try:
            wire.validate(msg, self.plans, h.items(), self.tasks.names if self.tasks else None)
        except ValueError:
            return fault(-32020, ident)
        requested = h["MCP-Protocol-Version"]
        if requested != wire.REVISION:
            return fault(-32022, ident, data={"requested": requested, "supported": [wire.REVISION]})
        if "id" not in msg:
            # Unknown notifications have no effects. HTTP cancellation is a disconnect.
            if not msg["method"].startswith("notifications/"):
                return fault(-32600)
            return web.Response(status=202, headers=NO_STORE)
        if self.tasks is not None:
            if time.time() >= expiry:
                return web.Response(status=401)
            reply = await self.tasks.dispatch(msg, expiry)
            if reply is not None:
                return web.Response(body=wire.encode(reply), content_type="application/json",
                                    status=status(reply), headers=NO_STORE)
        return await self.respond(req, raw, msg, expiry)

    async def respond(self, req, raw, msg, expiry):
        stream = None
        total = count = 0
        try:
            async with self.pool.lease(msg, expiry) as (worker, outcome):
                async for row, frame in worker.call(raw, msg):
                    done = wire.terminal(frame, msg)
                    count += 1
                    total += len(row) + 8
                    wire.require(count <= 256 and total <= 4 * wire.LIMIT and time.time() < expiry)
                    if done:
                        outcome.update(frame.get("result", {}))
                        if self.tasks and msg["method"] == "server/discover" and "result" in frame:
                            self.tasks.advertise(frame["result"])
                            row = wire.encode(frame)
                        if msg["method"] == "tools/list" and self.schemas:
                            for tool in outcome.get("tools", []):
                                name = tool["name"]
                                if name in self.schemas:
                                    local = wire.local_schema(self.schemas[name], self.plans[name])
                                    # Python considers True == 1. Compare typed schema values.
                                    wire.require(wire.encode(local) == wire.encode(tool["inputSchema"]))
                                    tool["inputSchema"] = self.schemas[name]
                            row = wire.encode(frame)
                        if stream is None:
                            return web.Response(body=row, content_type="application/json", status=status(frame),
                                                headers=NO_STORE)
                    if stream is None:
                        stream = web.StreamResponse(headers={**NO_STORE, "Content-Type": "text/event-stream",
                                                             "X-Accel-Buffering": "no"})
                        await stream.prepare(req)
                    async with asyncio.timeout(2):
                        await stream.write(b"data: " + row + b"\n\n")
                        if done:
                            await stream.write_eof()
                            return stream
                raise ValueError("Missing result")
        except Stale:
            return fault(-32602, msg["id"], 200)
        except Busy:
            self.pool.counts["busy"] += 1
            return fault(-32000, msg["id"], 503)
        except asyncio.CancelledError:
            self.pool.counts["disconnects"] += 1
            raise
        except (ValueError, OSError, TimeoutError):
            if stream is None:
                return fault(-32000, msg["id"], 502)
            if req.transport:
                req.transport.close()
            return stream


@asynccontextmanager
async def serve(pool, *, port=0, tls=None, policy=None, schemas=None, tasks=None):
    """Bind the literal loopback address. Enable TLS and authentication together."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        async with _serve_bound(pool, sock, tls=tls, policy=policy, schemas=schemas, tasks=tasks) as base:
            yield base


@asynccontextmanager
async def _serve_bound(pool, sock, *, tls, policy, schemas=None, tasks=None):
    """A supervisor can hold the same loopback endpoint across worker restarts."""
    wire.require(sock.family == socket.AF_INET and sock.getsockname()[0] == "127.0.0.1")
    wire.require((tls is None) == (policy is None))
    if tls is not None:
        wire.require(isinstance(tls, ssl.SSLContext) and tls.protocol == ssl.PROTOCOL_TLS_SERVER)
    base = ("https" if tls else "http") + f"://127.0.0.1:{sock.getsockname()[1]}"
    edge = Edge(base, pool, policy, schemas, tasks)
    pool.bind()
    app = web.Application(client_max_size=wire.LIMIT)
    app.router.add_route("*", "/{path:.*}", edge.dispatch)
    runner = web.AppRunner(app, access_log=None, handler_cancellation=True, auto_decompress=False,
                           shutdown_timeout=2, keepalive_timeout=5, max_headers=64)
    await runner.setup()
    try:
        await web.SockSite(runner, sock, ssl_context=tls).start()
        yield base
    finally:
        pool.draining = True
        try:
            if tasks is not None:
                await tasks.shutdown()
        finally:
            try:
                await runner.cleanup()
            finally:
                await pool.close()
