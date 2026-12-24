"""Race protected cancellation and host teardown against real packaged workers."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.remote.client import Remote
from tools.remote.fixture import SUBJECT, issuer
from tools.remote.server import serve
from tools.remote.wire import require
from tools.remote.workers import Pool, Worker
from .store import Store
from .tasks import TaskClient, Tasks

CALL = {"name": "stock.lookup", "arguments": {"sku": "A17"}}


class Starting(Worker):
    """Hold a bootstrapped worker at the startup boundary, before tool dispatch."""

    async def start(self):
        await super().start()
        self.ready.set()
        await asyncio.Event().wait()


async def entered(worker, job):
    async with asyncio.timeout(10):
        while not worker.counts["entered"]:
            require(not job.done())
            await asyncio.sleep(.005)


async def check(binary):
    def allow(owner, action, target, args):
        return owner == SUBJECT and (action.startswith("tasks/") or
                                     (target == CALL["name"] and args == CALL["arguments"]))

    async def launch(worker):
        result = (await client.request("tools/call", **CALL))["result"]
        key = result["taskId"]
        workers.append(worker)
        return key, asyncio.create_task(tasks.run(key, lambda: worker, generation=0))

    async def cancel(key):
        ack = await client.request("tasks/cancel", taskId=key)
        require(ack["result"] == {"resultType": "complete"})

    workers = []
    with TemporaryDirectory() as work:
        path = Path(work).resolve() / "cancel.db"
        tasks = Tasks(Store(path), SUBJECT, [CALL["name"]], allow)
        pool = Pool(lambda counts: Worker.example(binary, "--stdio-test", counts))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy, tasks=tasks) as base:
            mock.resource = base + "/mcp"
            client = TaskClient(Remote(base, tls=mock.trust, token=mock.sign()))

            boot = Starting.example(binary, "--stdio-test")
            boot.ready = asyncio.Event()
            starting, job = await launch(boot)
            await asyncio.wait_for(boot.ready.wait(), 10)
            await cancel(starting)
            await asyncio.wait_for(job, 5)

            waiting = Worker.example(binary, "--stdio-wait")
            running, job = await launch(waiting)
            await entered(waiting, job)
            await cancel(running)
            await asyncio.wait_for(job, 5)
            await cancel(running)

            completed, job = await launch(Worker.example(binary, "--stdio-test"))
            await asyncio.wait_for(job, 10)
            await cancel(completed)
            result = (await client.request("tasks/get", taskId=completed))["result"]
            require(result["status"] == "completed" and result["result"]["structuredContent"] == {"units": 7})

            active = Worker.example(binary, "--stdio-wait")
            interrupted, job = await launch(active)
            await entered(active, job)
            # Exit serve() without cancelling the scheduler or the durable task.

        await asyncio.wait_for(job, 1)
        require(tasks.draining and not pool.counts["entered"])
        reopened = Store(path)
        require({e.task_id: e.stage for e in reopened.recovery(SUBJECT)} == {
            starting: "cancelled", running: "cancelled", completed: "completed", interrupted: "running"})
        require(all(w.process.returncode == 0 and w.diagnostics.done() for w in workers))
        entries = [w.counts["entered"] for w in workers]
        stopped = [w.counts["stopped"] for w in workers]
        require(entries == [0, 1, 1, 1] and stopped == [0, 1, 0, 1])
        return {"entries": entries, "stopped": stopped, "reaped": len(workers)}
