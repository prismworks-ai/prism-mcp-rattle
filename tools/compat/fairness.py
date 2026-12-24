"""Protected FIFO drill. Gate real replies and advance only the SQLite clock."""
import asyncio
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.remote.client import Remote
from tools.remote.fixture import SUBJECT, issuer
from tools.remote.server import serve
from tools.remote.wire import require
from tools.remote.workers import Pool, Worker
from .cancellation import CALL
from .store import Store
from .tasks import TaskClient, Tasks


async def check(binary):
    now = int(time.time()) * 1000
    claims, workers = [], []
    replies = asyncio.Queue()

    class Observed(Store):
        def change(self, con, row, stage, payload=None, approved=False):
            super().change(con, row, stage, payload, approved)
            if stage == "running":
                # Record inside the write lock. Reply order can differ from claim order.
                claims.append(row["id"])

    class Held(Worker):
        async def call(self, raw, request):
            async for row, frame in super().call(raw, request):
                require(frame["result"]["structuredContent"] == {"units": 7})
                release = asyncio.Event()
                replies.put_nowait(release)
                await release.wait()
                yield row, frame

    def make():
        workers.append(Held.example(binary, "--stdio-test"))
        return workers[-1]

    def allow(owner, action, target, args):
        return owner == SUBJECT and (action.startswith("tasks/") or
                                     (target == CALL["name"] and args == CALL["arguments"]))

    async def submit(peer):
        return (await peer.request("tools/call", **CALL))["result"]["taskId"]

    async def arrived():
        return await asyncio.wait_for(replies.get(), 10)

    with TemporaryDirectory() as work:
        store = Observed(Path(work).resolve() / "fair.db", now=lambda: now)
        host = Tasks(store, SUBJECT, [CALL["name"]], allow, max_workers=2)
        pool = Pool(lambda counts: Worker.example(binary, "--stdio-test", counts))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy, tasks=host) as base:
            mock.resource = base + "/mcp"

            def client(**claims):
                return TaskClient(Remote(base, tls=mock.trust, token=mock.sign(**claims)))

            owner = client()
            expected = [await submit(owner) for _ in range(2)]
            expired = await submit(client(exp=now // 1000 + 30))
            cancelled = await submit(owner)
            expected.extend([await submit(owner) for _ in range(3)])
            scheduler = asyncio.create_task(host.run_queue(make))
            slow, lane = await arrived(), await arrived()
            require(claims == expected[:2] and host.workers_in_use == 2)
            require("result" in await owner.request("tasks/cancel", taskId=cancelled))
            now += 30000
            # Keep one slot occupied. Before each release, admit a newer task.
            for step in range(8):
                if step < 5:
                    expected.append(await submit(owner))
                lane.set()
                lane = await arrived()
                require(claims == expected[:step + 3] and host.workers_in_use == 2)
                now += 10
            lane.set()
            slow.set()
            async with asyncio.timeout(10):
                while True:
                    stages = {e.task_id: e.stage for e in await host.recovery()}
                    if all(stages.get(k) == "completed" for k in expected):
                        break
                    await asyncio.sleep(.01)
            require(stages[cancelled] == "cancelled" and expired not in stages)
            require(not scheduler.done())

        await scheduler
        require(claims == expected and len(workers) == 10 and not pool.counts["entered"])
        require(all(w.process.returncode == 0 and w.counts["entered"] == 1 for w in workers))
        require(host.queue_stats == {"claims": 10, "total_wait_ms": 90180,
                                     "max_wait_ms": 30020, "worker_errors": 0})
        return {**host.queue_stats, "arrivals": 5, "reaped": len(workers)}
