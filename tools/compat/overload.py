"""Protected admission drill with real workers and a five-row SQLite store."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.remote.client import Remote
from tools.remote.fixture import SUBJECT, issuer
from tools.remote.server import serve
from tools.remote.wire import require
from tools.remote.workers import Pool, Worker
from .cancellation import CALL, Starting
from .store import Store
from .tasks import TaskClient, Tasks, WorkerBusy


class Closing(Starting):
    """Hold the live process in cleanup until the supervisor releases it."""

    async def close(self):
        self.closing.set()
        try:
            await asyncio.wait_for(self.release.wait(), 5)
        finally:
            await super().close()


class Responding(Worker):
    """Pause delivery of a real handler result, without depending on machine speed."""

    async def call(self, raw, request):
        async for row, frame in super().call(raw, request):
            require(frame["result"]["structuredContent"] == {"units": 7})
            self.ready.set()
            await asyncio.Event().wait()
            yield row, frame


async def check(binary):
    def allow(owner, action, target, args):
        return owner == SUBJECT and (action.startswith("tasks/") or
                                     (target == CALL["name"] and args == CALL["arguments"]))

    def worker():
        workers.append(Worker.example(binary, "--stdio-test"))
        return workers[-1]

    async def refused(key):
        try:
            await host.run(key, worker, generation=0)
        except WorkerBusy:
            return
        raise ValueError("Excess task admitted")

    async def status(key):
        return (await client.request("tasks/get", taskId=key))["result"]["status"]

    async def cancel(key):
        reply = await client.request("tasks/cancel", taskId=key)
        require(reply["result"] == {"resultType": "complete"})

    boot = Closing.example(binary, "--stdio-test")
    boot.ready, boot.closing, boot.release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    active = Responding.example(binary, "--stdio-test")
    active.ready = asyncio.Event()
    workers = [boot, active]
    with TemporaryDirectory() as work:
        path = Path(work).resolve() / "overload.db"
        host = Tasks(Store(path, capacity=5), SUBJECT, [CALL["name"]], allow, max_workers=2)
        pool = Pool(lambda counts: Worker.example(binary, "--stdio-test", counts))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy, tasks=host) as base:
            mock.resource = base + "/mcp"
            client = TaskClient(Remote(base, tls=mock.trust, token=mock.sign()))
            keys = [(await client.request("tools/call", **CALL))["result"]["taskId"] for _ in range(5)]
            first, second, queued, cancelled, remaining = keys
            start = asyncio.create_task(host.run(first, lambda: boot, generation=0))
            running = asyncio.create_task(host.run(second, lambda: active, generation=0))
            try:
                async with asyncio.timeout(15):
                    await asyncio.gather(boot.ready.wait(), active.ready.wait())
                peak = host.workers_in_use
                require(peak == host.max_workers == 2)
                await asyncio.gather(*(refused(k) for k in keys[2:]))
                deferred = {e.task_id for e in await host.recovery() if e.stage == "queued" and e.generation == 0}
                require(deferred == set(keys[2:]) and len(workers) == 2)
                full = await client.request("tools/call", **CALL)
                require(full["error"]["code"] == -32000)
                require(await status(second) == await status(queued) == "working")
                await cancel(cancelled)
                require(await status(cancelled) == "cancelled")
                await cancel(first)
                await asyncio.wait_for(boot.closing.wait(), 3)
                await refused(queued)
                require(host.workers_in_use == 2 and len(workers) == 2)
            finally:
                boot.release.set()
            await asyncio.wait_for(start, 5)
            require(host.workers_in_use == 1 and boot.process.returncode == 0)
            await host.run(queued, worker, generation=0)
            require(await status(queued) == "completed")
            # Exit with a reply in flight and a queued generation still unclaimed.

        await asyncio.wait_for(running, 1)
        require(host.workers_in_use == 0 and not pool.counts["entered"])
        replacement = Tasks(Store(path, capacity=5), SUBJECT, [CALL["name"]], allow, max_workers=2)
        try:
            require({e.task_id: e.stage for e in await replacement.recovery()} == {
                first: "cancelled", second: "running", queued: "completed",
                cancelled: "cancelled", remaining: "queued"})
            await replacement.run(remaining, worker, generation=0)
            require(replacement.store.get(SUBJECT, remaining)["status"] == "completed")
        finally:
            await replacement.shutdown()
        require(len(workers) == 4 and all(w.process.returncode == 0 for w in workers))
        entries = [w.counts["entered"] for w in workers]
        require(entries == [0, 1, 1, 1])
        return {"peak": peak, "deferred": len(deferred), "store_error": full["error"]["code"],
                "entries": entries, "reaped": len(workers)}
