"""Explicit 2025-11-25 stdio compatibility. One session per connection, tools only."""
import asyncio

from tools.remote import wire

REVISION = "2025-11-25"
CAPS = "io.modelcontextprotocol/clientCapabilities"
INFO = {"name": "prism-legacy", "version": "0.1.0"}
METHODS = {"tools/list": {"cursor"}, "tools/call": {"name", "arguments"}}
MODERN_ERRORS = {-32020, -32021, -32022}


def response(key, result):
    return {"jsonrpc": "2.0", "id": key, "result": result}


def error(key, code):
    return {"jsonrpc": "2.0", "id": key, "error": {"code": code, "message": "Unavailable request."}}


def probe():
    return {"jsonrpc": "2.0", "id": "probe", "method": "server/discover",
            "params": {"_meta": {wire.VERSION: wire.REVISION, CAPS: {}}}}


def select(reply, *, status=None, timeout=False):
    """Classify a discovery probe only. No submitted effect or subsequent response is eligible."""
    if status is not None and (status not in (200, 400, 404, 405) or timeout):
        raise ValueError("HTTP negotiation failed")
    if timeout and reply is None:
        return REVISION
    if reply is None and status in (400, 404, 405):
        return REVISION
    wire.require(isinstance(reply, dict) and reply.get("jsonrpc") == "2.0" and "method" not in reply)
    wire.require(reply.get("id", "probe") == "probe" and ("result" in reply) != ("error" in reply))
    if "error" in reply:
        err = reply["error"]
        wire.require(isinstance(err, dict) and type(err.get("code")) is int and isinstance(err.get("message"), str))
        if err["code"] in MODERN_ERRORS:
            return wire.REVISION
        wire.require(status != 200)
        return REVISION
    result = reply["result"]
    wire.require(status in (None, 200) and reply.get("id") == "probe" and isinstance(result, dict)
                 and result.get("resultType") == "complete" and isinstance(result.get("supportedVersions"), list)
                 and wire.REVISION in result["supportedVersions"] and isinstance(result.get("capabilities"), dict))
    return wire.REVISION


class Server:
    """A serial stdio session backed by an ordinary modern Rattle worker."""
    def __init__(self, worker):
        self.worker = worker
        self.phase = "new"
        self.next_id = 0

    async def close(self):
        if self.phase != "closed":
            self.phase = "closed"
            await self.worker.close()

    async def handle(self, msg):
        key, method, params = msg.get("id"), msg.get("method"), msg.get("params", {})
        if self.phase == "closed":
            raise ValueError("Closed session")
        if (msg.get("jsonrpc") != "2.0" or not isinstance(method, str) or not isinstance(params, dict)
                or "result" in msg or "error" in msg):
            return error(None, -32600) if "id" in msg else None
        if "id" not in msg:
            if self.phase == "initializing" and method == "notifications/initialized" and not params:
                self.phase = "ready"
            return None
        if type(key) not in (int, str):
            return error(None, -32600)
        if method == "ping":
            return response(key, {})
        if method == "initialize":
            if self.phase != "new":
                return error(key, -32600)
            info = params.get("clientInfo")
            if (not isinstance(params.get("protocolVersion"), str) or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in ("name", "version"))):
                return error(key, -32602)
            await self.worker.start()
            self.phase = "initializing"
            return response(key, dict(protocolVersion=REVISION, capabilities={"tools": {}}, serverInfo=INFO))
        if method not in METHODS:
            return error(key, -32601)
        if self.phase != "ready":
            return error(key, -32600)
        if set(params) - METHODS[method] - {"_meta"} or not isinstance(params.get("_meta", {}), dict):
            return error(key, -32602)
        # Rebuild metadata. Never trust a legacy client to select a newer mode or a principal.
        fields = {k: v for k, v in params.items() if k != "_meta"}
        fields["_meta"] = {wire.VERSION: wire.REVISION, CAPS: {}}
        self.next_id += 1
        request = {"jsonrpc": "2.0", "method": method, "id": self.next_id, "params": fields}
        async for _, frame in self.worker.call(wire.encode(request), request):
            wire.require(wire.terminal(frame, request))
            if "error" in frame:
                return error(key, frame["error"]["code"])
            result = frame["result"]
            wire.require(result.get("resultType") == "complete")
            allowed = ("tools", "nextCursor") if method == "tools/list" else ("content", "isError", "structuredContent")
            return response(key, {k: result[k] for k in allowed if k in result})
        raise ValueError("Missing worker result")


class Client:
    """Tools-only client. Default modern pin. Legacy and probe modes require explicit selection."""
    def __init__(self, factory):
        self.factory = factory
        self.worker = None
        self.version = None
        self.closed = False
        self.next_id = 0
        self.busy = False

    async def close(self):
        self.closed = True
        if self.worker:
            await self.worker.close()
            self.worker = None

    async def connect(self, mode=wire.REVISION, timeout=5):
        wire.require(not self.closed and self.worker is None and mode in (wire.REVISION, REVISION, "auto"))
        wire.require(0 < timeout <= 30)
        try:
            if mode != REVISION:
                # A probe never shares a process with a downgraded session.
                self.worker = self.factory()
                await self.worker.start()
                try:
                    async with asyncio.timeout(timeout):
                        await self.worker.write(wire.encode(probe()) + b"\n")
                        row = await self.worker.receive()
                    wire.require(row is not None)
                    reply = wire.decode(row)
                    selected = select(reply)
                    if selected == wire.REVISION:
                        wire.require("result" in reply and isinstance(reply["result"]["capabilities"].get("tools"), dict))
                        self.version = selected
                        return
                except TimeoutError:
                    selected = select(None, timeout=True)
                wire.require(mode == "auto" and selected == REVISION)
                await self.worker.close()
                self.worker = None
            self.worker = self.factory()
            async with asyncio.timeout(timeout):
                await self.worker.start()
                params = {"protocolVersion": REVISION, "capabilities": {}, "clientInfo": INFO}
                reply = await self.exchange("initialize", params)
                result = reply.get("result", {})
                wire.require(result.get("protocolVersion") == REVISION and isinstance(result.get("serverInfo"), dict)
                             and isinstance(result.get("capabilities"), dict)
                             and isinstance(result["capabilities"].get("tools"), dict))
                await self.worker.write(wire.encode({"jsonrpc": "2.0", "method": "notifications/initialized"}) + b"\n")
                self.version = REVISION
        except BaseException:
            await self.close()
            raise

    async def exchange(self, method, params):
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}
        await self.worker.write(wire.encode(msg) + b"\n")
        row = await self.worker.receive()
        wire.require(row is not None)
        frame = wire.decode(row)
        wire.require(wire.terminal(frame, msg))
        return frame

    async def request(self, method, **params):
        wire.require(not self.closed and self.version and not self.busy and method in METHODS
                     and set(params) <= METHODS[method])
        self.busy = True
        try:
            if self.version == wire.REVISION:
                params["_meta"] = {wire.VERSION: wire.REVISION, CAPS: {}}
            async with asyncio.timeout(30):
                frame = await self.exchange(method, params)
            if "result" in frame:
                result = frame["result"]
                wire.require(isinstance(result.get("tools" if method == "tools/list" else "content"), list))
                if self.version == wire.REVISION:
                    wire.require(result.get("resultType") == "complete")
                else:
                    wire.require("resultType" not in result)
            return frame
        except BaseException:
            await self.close()
            raise
        finally:
            self.busy = False
