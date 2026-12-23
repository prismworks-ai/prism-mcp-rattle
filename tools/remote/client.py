"""HTTP client adapter for a single fixed endpoint and identity."""
import asyncio
import re
import ssl
from contextlib import aclosing, asynccontextmanager

from . import wire
from .auth import body, origin, session


class HTTPFailure(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP transport failed ({status})")
        self.status = status


class Remote:
    def __init__(self, base, *, tls=None, token=None, schemas=None):
        self.base = origin(base, plain=tls is None and token is None)
        if tls is not None:
            wire.require(isinstance(tls, ssl.SSLContext) and tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED)
        if token is not None:
            wire.require(base.startswith("https:") and re.fullmatch("[A-Za-z0-9._-]{1,6000}", token))
        self.tls, self.token = tls, token
        self.plans = {k: wire.annotations(v) for k, v in (schemas or {}).items()}

    def catalog(self, request, msg):
        result = msg.get("result")
        if request["method"] != "tools/list" or result is None:
            return False
        tools = result.get("tools")
        wire.require(isinstance(tools, list))
        plans = self.plans.copy() if "cursor" in request["params"] else {}
        accepted = []
        changed = False
        for tool in tools:
            wire.require(isinstance(tool, dict) and isinstance(tool.get("name"), str))
            name = tool["name"]
            wire.require(name not in plans)
            try:
                plans[name] = wire.annotations(tool.get("inputSchema"))
            except ValueError:
                continue
            if plans[name]:
                tool["inputSchema"] = wire.local_schema(tool["inputSchema"], plans[name])
                changed = True
            accepted.append(tool)
        wire.require(len(plans) <= 256 and sum(len(name) + sum(len(k) + sum(map(len, path))
                     for k, (path, _) in plan.items()) for name, plan in plans.items()) <= 65536)
        self.plans = plans
        result["tools"] = accepted
        return changed or len(accepted) != len(tools)

    @asynccontextmanager
    async def _post(self, http, headers, raw):
        async with http.post(self.base + "/mcp", headers=headers, ssl=self.tls,
                             data=raw, allow_redirects=False) as response:
            yield response

    async def exchange(self, raw, *, names=None):
        """One POST. Use aclosing on early exit to cancel the HTTP stream."""
        msg = wire.decode(raw)
        wire.require(msg.get("jsonrpc") == "2.0" and "method" in msg and
                     ("id" not in msg or type(msg["id"]) in (int, str)))
        headers = wire.headers(msg, self.plans, names)
        wire.require(headers["mcp-protocol-version"] == wire.REVISION)
        headers.update({"Content-Type": "application/json", "Accept": wire.ACCEPT})
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        async with session() as http, self._post(http, headers, raw) as res:
            if "id" not in msg:
                if res.status != 202 or await body(res, 0):
                    raise HTTPFailure(res.status)
                return
            if res.status not in (200, 400, 404):
                raise HTTPFailure(res.status)
            wire.require(len(res.headers.getall("Content-Type", [])) == 1 and
                         (res.charset or "utf-8").lower() == "utf-8" and "Content-Encoding" not in res.headers)
            if res.content_type == "application/json":
                data = await body(res, wire.LIMIT)
                reply = wire.decode(data)
                wire.require(wire.terminal(reply, msg) and (res.status == 200 or "error" in reply))
                yield wire.encode(reply) if self.catalog(msg, reply) else wire.line(data)
            elif res.status == 200 and res.content_type == "text/event-stream":
                async for data in wire.events(res.content):
                    reply = wire.decode(data)
                    done = wire.terminal(reply, msg)
                    yield wire.encode(reply) if done and self.catalog(msg, reply) else wire.line(data)
                    if done:
                        return
                raise HTTPFailure("incomplete stream")
            else:
                raise HTTPFailure(res.status)

    async def bridge(self, worker):
        """Pump a Rattle client process. Translate client cancellations to disconnects."""
        active = {}
        lock = asyncio.Lock()

        async def send(row):
            async with aclosing(self.exchange(row)) as stream:
                async for frame in stream:
                    async with lock:
                        await worker.write(frame + b"\n")

        try:
            async with asyncio.timeout(90), asyncio.TaskGroup() as group:
                await worker.start()
                while (row := await worker.receive()) is not None:
                    request = wire.decode(row)
                    if request.get("method") == "notifications/cancelled":
                        task = active.get(request["params"]["requestId"])
                        if task:
                            task.cancel()
                        continue
                    key = request.get("id", object())
                    wire.require(key not in active and len(active) < 8)
                    task = group.create_task(send(row))
                    active[key] = task
                    # A queued operation may be cancelled before its coroutine starts.
                    task.add_done_callback(lambda _, k=key: active.pop(k, None))
                for task in active.values():
                    task.cancel()
                wire.require(await worker.process.wait() == 0)
        finally:
            await asyncio.shield(worker.close())
