"""Opt-in polling profile for the 2026-07-28 Tasks extension."""
import asyncio
import contextvars
from concurrent.futures import ThreadPoolExecutor
import math
import sqlite3

from tools.remote import wire
from .store import Conflict, Missing

ID = "io.modelcontextprotocol/tasks"
CAPS = "io.modelcontextprotocol/clientCapabilities"
WORKER_TIMEOUT = 30
REQUEST_LIMIT = 8
CONTROL_METHODS = ("tasks/get", "tasks/cancel")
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


class WorkerBusy(RuntimeError):
    """The run was refused before touching SQLite. Keep the observed generation."""


class Draining(RuntimeError):
    """This host has stopped accepting new work."""


class Tasks:
    """Bind one immutable authenticated principal and server-chosen tools to an explicit store."""
    names = NAMES

    def __init__(self, store, owner, tools, allow, *, ttl_ms=60000, confirm=False, required=(),
                 confirmations=None, max_workers=4):
        wire.require(type(max_workers) is int and 1 <= max_workers <= 8)
        wire.require(isinstance(owner, str) and owner and tools and callable(allow))
        self.store, self.owner, self.allow = store, owner, allow
        self.tools, self.ttl = frozenset(tools), ttl_ms
        self.required = frozenset(required)
        wire.require(self.required <= self.tools and type(confirm) is bool)
        wire.require(confirmations is None or (not confirm and isinstance(confirmations, dict)))
        self.confirmations = dict.fromkeys(self.tools, 1) if confirm else dict(confirmations or {})
        wire.require(self.confirmations.keys() <= self.tools and
                     all(type(n) is int and 1 <= n <= 8 for n in self.confirmations.values()))
        self.draining = False
        # Lazily started dispatch threads cannot be consumed by worker claims
        # or unrelated work in the event loop's default executor.
        self._dispatch_pool = ThreadPoolExecutor(max_workers=REQUEST_LIMIT, thread_name_prefix="prism-tasks")
        self._requests = {}
        self._runs = {}
        self._max_workers = max_workers
        self._capacity_changed = asyncio.Event()
        self._cleanup_failed = False
        self._scheduler = None
        self._ready = asyncio.Event()
        self._queue_stats = dict(claims=0, total_wait_ms=0, max_wait_ms=0, worker_errors=0)

    @property
    def max_workers(self):
        return self._max_workers

    @property
    def workers_in_use(self):
        """Reservations from just before claim until cleanup finishes."""
        return len(self._runs)

    def _check_open(self):
        if self.draining:
            raise Draining("Task host is shutting down")
        if self._cleanup_failed:
            raise Draining("Worker cleanup failed. Inspect the host before replacement.")

    async def wait_for_capacity(self):
        """Wait for a scheduling opportunity. No claim, reservation or implicit replay."""
        while True:
            self._check_open()
            if self.workers_in_use < self.max_workers:
                return
            self._capacity_changed.clear()
            await self._capacity_changed.wait()

    def advertise(self, result):
        caps = result["capabilities"]
        ext = caps.setdefault("extensions", {})
        wire.require(ID not in ext)
        ext[ID] = {}

    def handle(self, msg, expires=math.inf):
        """Return None to preserve native synchronous dispatch for ordinary requests."""
        key, method, params = msg.get("id"), msg.get("method"), msg.get("params")
        if self.draining:
            return fault(key, -32000, "Task host unavailable.")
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
                if not isinstance(name, str) or name not in self.tools:
                    return None
                if not declared:
                    return missing(key) if name in self.required else None
                if self._cleanup_failed:
                    return fault(key, -32000, "Task host unavailable.")
                # A legacy task hint cannot select dispatch, lifetime or poll cadence.
                wire.require(set(params) <= {"name", "_meta", "arguments", "task"})
                args = params.get("arguments", {})
                wire.require(isinstance(args, dict))
                wire.require(self.allow(self.owner, "create", name, args))
                count = self.confirmations.get(name, 0)
                if count:
                    mode = params["_meta"][CAPS].get("elicitation")
                    if not isinstance(mode, dict) or (mode and "form" not in mode):
                        return fault(key, -32021, "Missing form capability.",
                                     {"requiredCapabilities": {"elicitation": {"form": {}}}})
                operation = {"name": name, "arguments": args, "confirm": count}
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

    def _track(self, group, job, method=None):
        # A disconnected caller cannot stop a SQLite thread or abandon a worker.
        def finished(job):
            del group[job]
            if group is self._runs:
                self._capacity_changed.set()
            elif method in ("tools/call", "tasks/update"):
                self._ready.set()
            if not job.cancelled():
                job.exception()  # The original waiter may already have disconnected.
        group[job] = method
        job.add_done_callback(finished)
        return job

    async def dispatch(self, msg, expiry):
        # Reserve one of the eight dispatches for each absent control method.
        # Disconnected requests still count until their SQLite thread finishes.
        method = msg.get("method")
        control = method if method in CONTROL_METHODS else None
        reserved = set(CONTROL_METHODS).difference(self._requests.values())
        reserved.discard(control)
        if self.draining or len(self._requests) + len(reserved) >= REQUEST_LIMIT:
            return fault(msg["id"], -32000, "Task host unavailable.")
        context = contextvars.copy_context()
        request = asyncio.get_running_loop().run_in_executor(
            self._dispatch_pool, context.run, self.handle, msg, expiry)
        return await asyncio.shield(self._track(self._requests, request, method if isinstance(method, str) else None))

    async def shutdown(self, *, timeout=5):
        """Stop admission and wait for owned work. Never infer a durable cancellation."""
        wire.require(type(timeout) in (int, float) and 0 <= timeout <= 30)
        self.draining = True
        self._dispatch_pool.shutdown(wait=False)
        self._capacity_changed.set()
        self._ready.set()
        owned = self._requests.keys() | self._runs.keys()
        if self._scheduler is not None:
            owned.add(self._scheduler)
        if owned:
            done, pending = await asyncio.wait(owned, timeout=timeout)
            if pending:
                # Keep references and allow another wait without cancelling cleanup.
                raise TimeoutError("Task host still draining")
            for job in done:
                if not job.cancelled() and not isinstance(job.exception(), (Conflict, Missing)):
                    job.result()
        if self._cleanup_failed:
            raise RuntimeError("Worker cleanup failed. Check for surviving processes.")

    async def recovery(self):
        """Inspect this authenticated owner's retained tasks without starting work."""
        return await asyncio.to_thread(self.store.recovery, self.owner)

    @property
    def queue_stats(self):
        """Aggregate time from eligibility to FIFO claim, in store clock milliseconds."""
        return self._queue_stats.copy()

    async def run_queue(self, factory):
        """Exclusively supervise this owner's ready queue until shutdown or cancellation."""
        self._check_open()
        wire.require(callable(factory))
        if self._scheduler is not None or self._runs:
            raise WorkerBusy("Another scheduler owns this host")
        self._scheduler = asyncio.create_task(self._serve_queue(factory))
        try:
            await self._scheduler
        finally:
            self._scheduler = None

    async def _serve_queue(self, factory):
        async def consume():
            while not self.draining and not self._cleanup_failed:
                self._ready.clear()
                if await self._supervise(factory):
                    continue
                # HTTP writes wake idle consumers. Direct store writes and
                # disconnected writers also become visible on the next scan.
                try:
                    await asyncio.wait_for(self._ready.wait(), .5)
                except TimeoutError:
                    pass

        async with asyncio.TaskGroup() as group:
            for _ in range(self.max_workers):
                group.create_task(consume())

    async def run(self, key, factory, *, generation=None):
        """Run one queued generation. Pass the observed generation when recovering."""
        self._check_open()
        if self._scheduler is not None:
            raise WorkerBusy("FIFO scheduler owns this host")
        await self._supervise(factory, (key, generation))

    async def _supervise(self, factory, target=None):
        # No await between admission and registration on the owning event loop.
        # Refuse excess work before claim, without an in-memory queue of handles.
        if self.workers_in_use >= self.max_workers:
            raise WorkerBusy("Deferred workers at capacity")
        stop = asyncio.Event()
        job = self._track(self._runs, asyncio.create_task(self._run(factory, target, stop)))
        try:
            return await asyncio.shield(job)
        except asyncio.CancelledError:
            stop.set()
            # A repeated cancellation can interrupt this wait, but the host
            # retains the job and shutdown still accounts for it.
            await asyncio.wait({job}, timeout=5)
            raise

    async def _run(self, factory, target, stop):
        if self.draining or stop.is_set() or self._cleanup_failed:
            return False
        if target is None:
            try:
                c = await asyncio.to_thread(self.store.claim_next, self.owner)
            except Conflict:
                return True  # Expiry between selection and the guarded update.
            if c is None:
                return False
            stats = self._queue_stats
            stats["claims"] += 1
            stats["total_wait_ms"] += c.wait_ms
            stats["max_wait_ms"] = max(stats["max_wait_ms"], c.wait_ms)
        else:
            key, generation = target
            c = await asyncio.to_thread(self.store.claim, self.owner, key, generation=generation)
        if self.draining or stop.is_set() or self._cleanup_failed:
            return False
        try:
            await self._execute(c, factory, stop)
        except (Conflict, Missing):
            pass  # Cancellation or expiry won after the claim.
        except (OSError, ValueError):
            if target is not None or self._cleanup_failed:
                raise
            # An interrupted operation remains running for review. Other
            # eligible work can progress once the worker has closed.
            self._queue_stats["worker_errors"] += 1
        return True

    async def _execute(self, c, factory, stop):
        op = c.operation
        # Boolean flags in older stores represent zero or one approval.
        count = int(op["confirm"]) if type(op["confirm"]) is bool else op["confirm"]
        if (op["name"] not in self.tools or type(count) is not int
                or not self.confirmations.get(op["name"], 0) <= count <= 8
                or not self.allow(self.owner, "execute", op["name"], op["arguments"])):
            await asyncio.to_thread(self.store.fail, c, {"code": -32602, "message": "Operation unavailable."})
            return
        if count and not c.approved:
            await asyncio.to_thread(self.store.confirm, c, "Approve the pending operation?", count=count)
            return
        # The worker is an ordinary Rattle driver with its own immutable principal,
        # schema, authorization and output checks. Do not copy incoming metadata.
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": op["name"], "arguments": op["arguments"],
                          "_meta": {wire.VERSION: wire.REVISION, CAPS: {}}}}

        def stopping():
            return self.draining or stop.is_set()

        async def check_claim():
            if stopping() or not await asyncio.to_thread(self.store.active, c) or stopping():
                raise Conflict

        async def receive():
            if stopping():
                raise Conflict
            async for _, reply in worker.call(wire.encode(msg), msg):
                wire.require(wire.terminal(reply, msg))
                return reply
            raise ValueError("Incomplete task result")

        async def watch(work):
            # Supervise startup and execution with one deadline. Only the
            # supervisor touches SQLite, so cancelling work cannot detach a write.
            operation = asyncio.create_task(work)
            try:
                while True:
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        raise TimeoutError("Task worker timed out")
                    await asyncio.wait({operation}, timeout=min(.1, remaining))
                    await check_claim()
                    if operation.done():
                        if loop.time() >= deadline:
                            raise TimeoutError("Task worker timed out")
                        return operation.result()
            finally:
                operation.cancel()
                await asyncio.gather(operation, return_exceptions=True)

        await check_claim()
        worker = factory()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + WORKER_TIMEOUT
        try:
            await watch(worker.start())
            if stopping():
                return
            if not self.allow(self.owner, "execute", op["name"], op["arguments"]):
                await asyncio.to_thread(self.store.fail, c, {"code": -32602, "message": "Operation unavailable."})
                return
            await check_claim()
            frame = await watch(receive())
            if stopping():
                return
            # The store serializes this last race with tasks/cancel. Once
            # submitted, wait for the write even if shutdown begins.
            if "error" in frame:
                await asyncio.to_thread(self.store.fail, c, frame["error"])
            else:
                await asyncio.to_thread(self.store.complete, c, frame["result"])
        finally:
            try:
                await worker.close()
            except (Exception, asyncio.CancelledError):
                # We cannot assume a failed close actually reaped its process.
                self._cleanup_failed = True
                raise


class TaskClient:
    """Explicit requests only. Persist task IDs under the correct identity in the host."""
    names = NAMES

    def __init__(self, remote):
        self.remote = remote
        self.counter = 0

    async def poll(self, task, *, timeout=30, max_polls=60):
        """Fetch details until input, a terminal state or an RPC error. Never submit answers."""
        wire.require(isinstance(task, dict) and isinstance(task.get("taskId"), str)
                     and 1 <= len(task["taskId"]) <= 256)
        wire.require(type(timeout) in (float, int) and 0 < timeout <= 86400
                     and type(max_polls) is int and 1 <= max_polls <= 10000)
        key = task["taskId"]
        async with asyncio.timeout(timeout):
            for _ in range(max_polls):
                delay = task.get("pollIntervalMs", 500)
                wire.require(type(delay) is int and delay >= 0)
                if delay >= timeout * 1000:
                    raise TimeoutError("Poll interval exceeds local deadline")
                await asyncio.sleep(max(10, delay) / 1000)
                reply = await self.request("tasks/get", taskId=key)
                if "error" in reply or reply["result"]["status"] != "working":
                    return reply
                task = reply["result"]
        raise TimeoutError("Task poll limit reached")

    async def request(self, method, **params):
        self.counter += 1
        features = {"extensions": PROFILE, "elicitation": {"form": {}}}
        params["_meta"] = {wire.VERSION: wire.REVISION, CAPS: features}
        msg = {"jsonrpc": "2.0", "id": self.counter, "method": method, "params": params}
        reply = None
        async for row in self.remote.exchange(wire.encode(msg), names=self.names):
            wire.require(reply is None)
            reply = wire.decode(row)
            wire.require(wire.terminal(reply, msg))
        wire.require(reply is not None)
        if "error" in reply:
            err = reply["error"]
            wire.require(type(err.get("code")) is int and isinstance(err.get("message"), str))
            return reply
        r = reply["result"]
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
            wire.require(isinstance(r.get("status"), str) and r["status"] in keys)
            wire.require("requestState" not in r and isinstance(r.get("statusMessage", ""), str))
            if method == "tasks/get":
                field = keys[r["status"]]
                wire.require({k for k in ("inputRequests", "result", "error") if k in r}
                             == ({field} if field else set()))
                if field:
                    wire.require(isinstance(r[field], dict))
                if field == "inputRequests":
                    wire.require(r[field])
                    for item in r[field].values():
                        wire.require(isinstance(item, dict) and item.get("method") == "elicitation/create")
                        details = item.get("params")
                        wire.require(isinstance(details, dict) and details.get("mode", "form") == "form"
                                     and isinstance(details.get("message"), str)
                                     and isinstance(details.get("requestedSchema"), dict))
            else:
                wire.require(not {"inputRequests", "result", "error"}.intersection(r))
            wire.require("ttlMs" in r and (r["ttlMs"] is None or type(r["ttlMs"]) is int and r["ttlMs"] >= 0))
            wire.require(type(r.get("pollIntervalMs", 0)) is int and r.get("pollIntervalMs", 0) >= 0)
            wire.require(all(isinstance(r.get(k), str) for k in ("createdAt", "lastUpdatedAt")))
            if method == "tasks/get" and r["status"] == "completed":
                # The pinned extension examples omit the nested discriminator.
                wire.require(r["result"].get("resultType", "complete") == "complete"
                             and isinstance(r["result"].get("content"), list)
                             and type(r["result"].get("isError", False)) is bool)
            if method == "tasks/get" and r["status"] == "failed":
                wire.require(type(r["error"].get("code")) is int and isinstance(r["error"].get("message"), str))
        elif method in ("tasks/update", "tasks/cancel"):
            wire.require(set(r) <= {"resultType", "_meta"})
        elif method == "tools/call" and kind == "complete":
            wire.require(isinstance(r.get("content"), list))
        return reply
