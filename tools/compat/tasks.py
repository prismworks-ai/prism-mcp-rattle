"""Opt-in polling profile for the 2026-07-28 Tasks extension."""
import asyncio
import math
import sqlite3

from tools.remote import wire
from .store import Conflict

ID = "io.modelcontextprotocol/tasks"
CAPS = "io.modelcontextprotocol/clientCapabilities"
NAMES = {f"tasks/{m}": "taskId" for m in ("get", "update", "cancel")}
PROFILE = {ID: {}}
DONE = {"resultType": "complete"}


def capability(params):
    meta = params.get("_meta")
    wire.require(isinstance(meta, dict) and meta.get(wire.VERSION) == wire.REVISION)
    caps = meta.get(CAPS)
    wire.require(isinstance(caps, dict))
    if "io.modelcontextprotocol/clientInfo" in meta:
        client = meta["io.modelcontextprotocol/clientInfo"]
        wire.require(isinstance(client, dict) and all(isinstance(client.get(k), str) for k in ("name", "version")))
    for name in ("elicitation", "sampling", "roots", "experimental"):
        wire.require(isinstance(caps.get(name, {}), dict))
    wire.require(all(isinstance(caps.get("elicitation", {}).get(k, {}), dict) for k in ("form", "url")))
    ext = caps.get("extensions", {})
    wire.require(isinstance(ext, dict) and all(isinstance(v, dict) for v in ext.values()))
    return ext.get(ID) == {}


def fault(key, code, message, data=None):
    error = {"code": code, "message": message}
    if data:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": key, "error": error}


def missing(key):
    return fault(key, -32021, "Missing capability.", {"requiredCapabilities": {"extensions": PROFILE}})


class Tasks:
    """Bind one immutable authenticated principal and server-chosen tools to an explicit store."""
    names = NAMES

    def __init__(self, store, owner, tools, allow, *, ttl_ms=60000, confirm=False):
        wire.require(isinstance(owner, str) and owner and tools and callable(allow))
        self.store, self.owner, self.allow = store, owner, allow
        self.tools, self.ttl, self.confirm = frozenset(tools), ttl_ms, confirm
        self.busy = 0

    def advertise(self, result):
        caps = result["capabilities"]
        ext = caps.setdefault("extensions", {})
        wire.require(ID not in ext)
        ext[ID] = {}

    def handle(self, msg, expires=math.inf):
        """Return None to preserve native synchronous dispatch for ordinary requests."""
        key, method, params = msg.get("id"), msg.get("method"), msg.get("params")
        if (type(key) not in (str, int) or not isinstance(params, dict) or msg.get("jsonrpc") != "2.0"
                or not isinstance(method, str) or "result" in msg or "error" in msg):
            return fault(key, -32600, "Invalid request.")
        notifications = params.get("notifications")
        listens = method == "subscriptions/listen" and isinstance(notifications, dict) and "taskIds" in notifications
        if not listens and method not in NAMES and method != "tools/call":
            return None
        try:
            declared = capability(params)
            if method == "tools/call":
                name = params.get("name")
                if not declared or not isinstance(name, str) or name not in self.tools:
                    return None
                wire.require(set(params) <= {"name", "_meta", "arguments"})
                args = params.get("arguments", {})
                wire.require(isinstance(args, dict))
                wire.require(self.allow(self.owner, "create", name, args))
                if self.confirm:
                    mode = params["_meta"][CAPS].get("elicitation")
                    if not isinstance(mode, dict) or not isinstance(mode.get("form"), dict):
                        return fault(key, -32021, "Missing form capability.",
                                     {"requiredCapabilities": {"elicitation": {"form": {}}}})
                operation = {"name": name, "arguments": args, "confirm": self.confirm}
                until = None if math.isinf(expires) else int(expires * 1000)
                data = self.store.create(self.owner, operation, self.ttl, until=until)
                result = {"resultType": "task", **data}
            else:
                if not declared:
                    return missing(key)
                if listens:
                    return fault(key, -32602, "Use polling for tasks.")
                task_id = params.get("taskId")
                wire.require(isinstance(task_id, str) and 1 <= len(task_id) <= 256)
                expected = {"_meta", "taskId"}
                if method == "tasks/update":
                    expected.add("inputResponses")
                wire.require(set(params) == expected and self.allow(self.owner, method, task_id, {}))
                if method == "tasks/get":
                    result = {**DONE, **self.store.get(self.owner, task_id)}
                elif method == "tasks/update":
                    self.store.update(self.owner, task_id, params["inputResponses"])
                    result = DONE
                else:
                    self.store.cancel(self.owner, task_id)
                    result = DONE
            return {"jsonrpc": "2.0", "id": key, "result": result}
        except (ValueError, KeyError, TypeError):
            return fault(key, -32602, "Unavailable task or invalid parameters.")
        except OverflowError:
            return fault(key, -32000, "Task capacity reached.")
        except sqlite3.Error:
            return fault(key, -32603, "Storage unavailable.")

    async def dispatch(self, msg, expiry):
        if self.busy >= 8:
            return fault(msg["id"], -32000, "Task capacity reached.")
        self.busy += 1
        try:
            return await asyncio.to_thread(self.handle, msg, expiry)
        finally:
            self.busy -= 1

    async def run(self, key, factory):
        """One explicit scheduler step. Claimed work is never retried automatically."""
        c = await asyncio.to_thread(self.store.claim, self.owner, key)
        op = c.operation
        if op["name"] not in self.tools or not self.allow(self.owner, "execute", op["name"], op["arguments"]):
            self.store.fail(c, {"code": -32602, "message": "Operation unavailable."})
            return
        if op["confirm"] and not c.approved:
            self.store.confirm(c, "Approve the pending operation?")
            return
        # The worker is an ordinary Rattle driver with its own immutable principal,
        # schema, authorization and output checks. Do not copy incoming metadata.
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": op["name"], "arguments": op["arguments"],
                          "_meta": {wire.VERSION: wire.REVISION, CAPS: {}}}}
        worker = factory()
        try:
            async with asyncio.timeout(30):
                await worker.start()
                if not self.store.active(c):
                    return
                if not self.allow(self.owner, "execute", op["name"], op["arguments"]):
                    self.store.fail(c, {"code": -32602, "message": "Operation unavailable."})
                    return
                async def receive():
                    async for _, reply in worker.call(wire.encode(msg), msg):
                        wire.require(wire.terminal(reply, msg))
                        return reply
                    raise ValueError("Incomplete task result")

                reading = asyncio.create_task(receive())
                try:
                    while not reading.done():
                        await asyncio.wait([reading], timeout=.1)
                        if not self.store.active(c):
                            return
                    frame = reading.result()
                    if "error" in frame:
                        self.store.fail(c, frame["error"])
                    else:
                        self.store.complete(c, frame["result"])
                finally:
                    reading.cancel()
                    await asyncio.gather(reading, return_exceptions=True)
        except Conflict:
            return
        finally:
            await asyncio.shield(worker.close())


class TaskClient:
    """Explicit requests only. Persist task IDs under the correct identity in the host."""
    names = NAMES

    def __init__(self, remote):
        self.remote = remote
        self.counter = 0

    async def request(self, method, **params):
        self.counter += 1
        features = {"extensions": PROFILE, "elicitation": {"form": {}}}
        params["_meta"] = {wire.VERSION: wire.REVISION, CAPS: features}
        msg = {"jsonrpc": "2.0", "id": self.counter, "method": method, "params": params}
        rows = [wire.decode(row) async for row in self.remote.exchange(wire.encode(msg), names=self.names)]
        wire.require(len(rows) == 1 and wire.terminal(rows[0], msg))
        if "error" in rows[0]:
            err = rows[0]["error"]
            wire.require(type(err.get("code")) is int and isinstance(err.get("message"), str))
            return rows[0]
        r = rows[0]["result"]
        kind = r.get("resultType")
        if kind == "task":
            wire.require(method == "tools/call")
        elif kind == "input_required":
            wire.require(method == "tools/call")
        else:
            wire.require(kind == "complete")
        if method == "tasks/get" or kind == "task":
            wire.require(isinstance(r.get("taskId"), str) and 1 <= len(r["taskId"]) <= 256)
            if method == "tasks/get":
                wire.require(r["taskId"] == params["taskId"])
            keys = {"working": None, "input_required": "inputRequests", "completed": "result",
                    "cancelled": None, "failed": "error"}
            wire.require(r.get("status") in keys)
            if method == "tasks/get":
                field = keys[r["status"]]
                wire.require({k for k in ("inputRequests", "result", "error") if k in r}
                             == ({field} if field else set()))
                if field:
                    wire.require(isinstance(r[field], dict))
            wire.require("ttlMs" in r and (r["ttlMs"] is None or type(r["ttlMs"]) is int and r["ttlMs"] >= 0))
            wire.require(type(r.get("pollIntervalMs", 0)) is int and r.get("pollIntervalMs", 0) >= 0)
            wire.require(all(isinstance(r.get(k), str) for k in ("createdAt", "lastUpdatedAt")))
            if method == "tasks/get" and r["status"] == "completed":
                wire.require(isinstance(r["result"].get("content"), list)
                             and type(r["result"].get("isError", False)) is bool)
            if method == "tasks/get" and r["status"] == "failed":
                wire.require(type(r["error"].get("code")) is int and isinstance(r["error"].get("message"), str))
        elif method in ("tasks/update", "tasks/cancel"):
            wire.require(set(r) <= {"resultType", "_meta"})
        elif method == "tools/call" and kind == "complete":
            wire.require(isinstance(r.get("content"), list))
        return rows[0]
