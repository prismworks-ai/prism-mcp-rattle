"""Task conformance and failure tests using temporary, host-owned SQLite files."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import asyncio
import sqlite3
import threading
import unittest
from unittest.mock import patch

from tools.remote import wire
from .store import Store, Missing, Conflict
from .tasks import CAPS, ID, Draining, TaskClient, Tasks, NAMES, WorkerBusy

TOOL = "stock.lookup"
GOOD = {"name": TOOL, "arguments": {"sku": "A17"}}
OUTPUT = {"resultType": "complete", "content": [{"type": "text", "text": "seven"}]}


def request(method, **params):
    params["_meta"] = {wire.VERSION: wire.REVISION, CAPS: {"extensions": {ID: {}}, "elicitation": {"form": {}}}}
    return {"jsonrpc": "2.0", "id": "test", "method": method, "params": params}


class Durable(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = 1800000000000
        self.path = Path(temp.name).resolve() / "jobs.db"
        self.store = self.open()
        self.host = Tasks(self.store, "a", [TOOL], lambda *_: True)
        self.key = self.host.handle(request("tools/call", **GOOD))["result"]["taskId"]

    def open(self):
        return Store(self.path, now=lambda: self.now, capacity=2)

    def test_creation_and_restart(self):
        store = self.open()
        self.assertEqual(store.get("a", self.key)["status"], "working")
        self.assertEqual(store.pending("a"), [(self.key, "queued", 0)])
        c = store.claim("a", self.key)
        self.assertEqual(c.operation["arguments"], GOOD["arguments"])
        current = self.open()
        self.assertEqual(current.pending("a"), [(self.key, "running", 1)])
        with self.assertRaises(Conflict):
            current.claim("a", self.key)
        current.reconcile("a", self.key, 1, result=OUTPUT)
        self.assertEqual(store.get("a", self.key)["result"], OUTPUT)
        self.assertFalse(store.active(c))
        with self.assertRaises(Conflict):
            current.reconcile("a", self.key, 1, result=OUTPUT)

    def test_snapshot_is_owner_scoped_and_has_no_payloads(self):
        self.store.create("b", GOOD, 1000)
        entry, = self.open().recovery("a")
        self.assertEqual((entry.task_id, entry.stage, entry.generation, entry.expires_ms),
                         (self.key, "queued", 0, self.now + 60000))
        self.assertEqual(set(vars(entry)), {"task_id", "stage", "generation", "expires_ms"})
        self.assertNotIn(self.key, repr(entry))
        self.assertEqual(self.open().recovery("other"), ())
        with self.assertRaises(Missing):
            self.store.claim("b", self.key, generation=entry.generation)

    def test_stale_queue_snapshot_cannot_consume_later_approval(self):
        old, = self.store.recovery("a")
        self.store.confirm(self.store.claim("a", self.key), "Proceed?")
        field, = self.store.get("a", self.key)["inputRequests"]
        self.store.update("a", self.key, {field: {"action": "accept", "content": {"confirm": True}}})
        with self.assertRaises(Conflict):
            self.open().claim("a", self.key, generation=old.generation)
        fresh, = self.open().recovery("a")
        self.assertGreater(fresh.generation, old.generation)
        self.assertTrue(self.store.claim("a", self.key, generation=fresh.generation).approved)

    def test_interrupted_claim_needs_exact_reconciliation(self):
        claim = self.store.claim("a", self.key)
        current = self.open()
        for generation in (True, 1.0, claim.generation + 1):
            with self.assertRaises(ValueError):
                current.reconcile("a", self.key, generation, result=OUTPUT)
        with self.assertRaises(Missing):
            current.reconcile("b", self.key, claim.generation, result=OUTPUT)
        self.assertTrue(current.active(claim))
        error = {"code": -32603, "message": "Confirmed failure"}
        current.reconcile("a", self.key, claim.generation, error=error)
        self.assertEqual(self.open().get("a", self.key)["error"], error)
        with self.assertRaises(Conflict):
            self.store.complete(claim, OUTPUT)

    def test_exact_deadline_purges_all_stages_on_open(self):
        store = Store(self.path, now=lambda: self.now, capacity=6)
        keys = [store.create("a", GOOD, 60000)["taskId"] for _ in range(5)]
        running = store.claim("a", keys[0])
        store.confirm(store.claim("a", keys[1]), "Approve?")
        store.complete(store.claim("a", keys[2]), OUTPUT)
        store.fail(store.claim("a", keys[3]), {"code": -32603, "message": "Failed"})
        store.cancel("a", keys[4])
        self.now += 59999
        self.assertEqual({row.stage for row in store.recovery("a")},
                         {"queued", "running", "input_required", "completed", "failed", "cancelled"})
        self.now += 1
        reopened = self.open()
        # Inspect before any other store operation could trigger cleanup.
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM prism_tasks_v1").fetchone()[0], 0)
        db.close()
        with self.assertRaises(Missing):
            reopened.reconcile("a", keys[0], running.generation, result=OUTPUT)
        self.assertFalse(reopened.active(running))

    def test_competing_workers(self):
        other = self.open()
        def attempt(store):
            try:
                return store.claim("a", self.key)
            except Conflict:
                return None
        with ThreadPoolExecutor(2) as pool:
            claims = [c for c in pool.map(attempt, [self.store, other]) if c]
        self.assertEqual(len(claims), 1)
        other.cancel("a", self.key)
        with self.assertRaises(Conflict):
            self.store.complete(claims[0], OUTPUT)
        self.assertEqual(self.store.get("a", self.key)["status"], "cancelled")

    def test_owner_policy_and_expiry(self):
        foreign = Tasks(self.store, "b", [TOOL], lambda *_: True)
        denied = Tasks(self.store, "a", [TOOL], lambda *_: False)
        for host in (foreign, denied):
            for m in NAMES:
                msg = request(m, taskId=self.key)
                if m == "tasks/update":
                    msg["params"]["inputResponses"] = {"x": {}}
                self.assertEqual(host.handle(msg)["error"]["code"], -32602)
        self.assertEqual(self.store.pending("b"), [])
        c = self.store.claim("a", self.key)
        self.now += 60000
        self.assertFalse(self.store.active(c))
        with self.assertRaises(Missing):
            self.store.complete(c, OUTPUT)
        self.assertEqual(self.host.handle(request("tasks/get", taskId=self.key))["error"]["code"], -32602)

    def test_business_and_protocol_failures(self):
        self.store.complete(self.store.claim("a", self.key), dict(OUTPUT, isError=True))
        self.store.cancel("a", self.key)
        self.assertEqual(self.store.get("a", self.key)["status"], "completed")
        key = self.store.create("a", GOOD, 1000)["taskId"]
        with self.assertRaises(OverflowError):
            self.store.create("a", GOOD, 1000)
        claim = self.store.claim("a", key)
        self.store.fail(claim, {"code": -32602, "message": "Unavailable."})
        self.assertEqual(self.store.get("a", key)["status"], "failed")

    def test_capability_is_per_request(self):
        for method in [*NAMES, "tools/call", "subscriptions/listen"]:
            msg = request(method, notifications={"taskIds": [self.key]})
            msg["params"]["_meta"][CAPS] = {}
            if method == "tools/call":
                self.assertIsNone(self.host.handle(msg))
            else:
                self.assertEqual(self.host.handle(msg)["error"]["code"], -32021)
        out = {}
        self.host.advertise({"capabilities": out})
        self.assertEqual(out, {"extensions": {ID: {}}})
        msg = request("tools/call", **GOOD)
        msg["params"]["_meta"][CAPS]["extensions"][ID] = {"revision": "unknown"}
        self.assertIsNone(self.host.handle(msg))
        self.assertIsNone(self.host.handle(request("tasks/list")))

    def test_required_and_form_capabilities(self):
        host = Tasks(self.store, "a", [TOOL], lambda *_: True, required=[TOOL], confirmations={TOOL: 2})
        call = request("tools/call", **GOOD)
        caps = call["params"]["_meta"][CAPS]
        del caps["extensions"]
        err = host.handle(call)["error"]
        self.assertEqual(err["code"], -32021)
        self.assertEqual(err["data"]["requiredCapabilities"], {"extensions": {ID: {}}})
        caps["extensions"] = {ID: {}}
        caps["elicitation"] = {"url": {}}
        self.assertEqual(host.handle(call)["error"]["code"], -32021)
        caps["elicitation"] = {}
        call["params"]["task"] = {"ttl": 1}
        self.assertEqual(host.handle(call)["result"]["ttlMs"], 60000)
        for bad in ({"required": ["unknown"]}, {"confirmations": {TOOL: 9}}, {"confirmations": {TOOL: True}}):
            with self.assertRaises(ValueError):
                Tasks(self.store, "a", [TOOL], lambda *_: True, **bad)

    def test_partial_confirmation_is_atomic_across_restarts(self):
        self.store.confirm(self.store.claim("a", self.key), "Proceed?", count=2)
        def pending():
            return self.open().get("a", self.key)["inputRequests"]
        first, second = pending()
        yes = {"action": "accept", "content": {"confirm": True, "name": "sample"}}
        with self.assertRaises(ValueError):
            self.store.update("a", self.key, {first: yes, second: {"action": "accept", "content": {"confirm": 1}}})
        self.assertEqual(set(pending()), {first, second})
        self.store.update("a", self.key, {first: yes})
        self.assertEqual(list(pending()), [second])
        with self.assertRaises(Conflict):
            self.open().claim("a", self.key)
        self.open().update("a", self.key, {first: {"action": "decline"}, second: yes})
        self.assertTrue(self.store.claim("a", self.key).approved)

    def test_concurrent_answers_preserve_a_veto(self):
        self.store.confirm(self.store.claim("a", self.key), "Proceed?", count=2)
        first, second = self.store.get("a", self.key)["inputRequests"]
        yes = {"action": "accept", "content": {"confirm": True}}
        no = {"action": "accept", "content": {"confirm": False}}
        other = self.open()
        with ThreadPoolExecutor(2) as pool:
            approve = pool.submit(self.store.update, "a", self.key, {first: yes})
            veto = pool.submit(other.update, "a", self.key, {second: no})
            approve.result()
            veto.result()
        other.update("a", self.key, {first: yes, second: yes})
        self.assertEqual(self.open().get("a", self.key)["status"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.claim("a", self.key)

    def test_confirmation_is_single_use(self):
        self.store.confirm(self.store.claim("a", self.key), "Proceed?")
        field, = self.open().get("a", self.key)["inputRequests"]
        reply = {"action": "accept", "content": {"confirm": True}}
        def update(key, value):
            return self.host.handle(request("tasks/update", taskId=self.key, inputResponses={key: value}))
        update("unknown", reply)
        self.assertEqual(self.store.get("a", self.key)["status"], "input_required")
        self.assertIn("error", update(field, {"action": "accept", "content": {"confirm": 1}}))
        self.assertEqual(update(field, reply)["result"], {"resultType": "complete"})
        update(field, {"action": "cancel"})
        self.assertTrue(self.store.claim("a", self.key).approved)

    def test_credential_expiry_and_decline(self):
        other = self.host.handle(request("tools/call", **GOOD), (self.now + 5000) / 1000)["result"]
        self.assertEqual(other["ttlMs"], 5000)
        self.now += 5000
        with self.assertRaises(Missing):
            self.store.get("a", other["taskId"])
        c = self.store.claim("a", self.key)
        self.store.confirm(c, "Approve?")
        k, = self.store.get("a", self.key)["inputRequests"]
        self.store.update("a", self.key, {k: {"action": "decline"}})
        self.assertEqual(self.store.get("a", self.key)["status"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.claim("a", self.key)

    def test_task_routing_headers(self):
        for method in NAMES:
            msg = request(method, taskId=self.key)
            headers = wire.headers(msg, {}, NAMES)
            self.assertEqual(headers["mcp-name"], self.key)
            wire.validate(msg, {}, headers.items(), NAMES)
            headers["mcp-name"] = "foreign"
            with self.assertRaises(ValueError):
                wire.validate(msg, {}, headers.items(), NAMES)


def details(status="working", **extra):
    return {"resultType": "complete", "taskId": "job", "status": status, "ttlMs": None,
            "createdAt": "2026-07-28T01:00:00Z", "lastUpdatedAt": "2026-07-28T01:00:00Z", **extra}


class PausedWorker:
    """Deterministic boundaries, including an uncooperative late reply."""

    def __init__(self):
        self.started, self.entered, self.closing = (asyncio.Event() for _ in range(3))
        self.start_gate, self.reply_gate, self.close_gate = (asyncio.Event() for _ in range(3))
        self.start_gate.set()
        self.close_gate.set()
        self.closed = self.late = 0

    async def start(self):
        self.started.set()
        await self.start_gate.wait()

    async def call(self, raw, msg):
        self.entered.set()
        try:
            await self.reply_gate.wait()
        except asyncio.CancelledError:
            self.late += 1
        yield b"", {"jsonrpc": "2.0", "id": msg["id"], "result": OUTPUT}

    async def close(self):
        self.closing.set()
        await self.close_gate.wait()
        self.closed += 1


class Races(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Store(Path(temp.name).resolve() / "jobs.db")
        self.host = Tasks(self.db, "a", [TOOL], lambda *_: True)
        self.key = self.host.handle(request("tools/call", **GOOD))["result"]["taskId"]
        self.worker = PausedWorker()
        self.addAsyncCleanup(self.host.shutdown)
        self.addCleanup(self.worker.close_gate.set)

    def stage(self):
        return Store(self.db.path).recovery("a")[0].stage

    async def launch(self, *, starting=False):
        if starting:
            self.worker.start_gate.clear()
        job = asyncio.create_task(self.host.run(self.key, lambda: self.worker))
        marker = self.worker.started if starting else self.worker.entered
        await asyncio.wait_for(marker.wait(), 2)
        return job

    async def cancel(self):
        reply = await self.host.dispatch(request("tasks/cancel", taskId=self.key), float("inf"))
        self.assertEqual(reply["result"], {"resultType": "complete"})

    async def test_cancel_during_start(self):
        job = await self.launch(starting=True)
        await self.cancel()
        await asyncio.wait_for(job, 2)
        self.assertFalse(self.worker.entered.is_set())
        self.assertEqual((self.stage(), self.worker.closed), ("cancelled", 1))

    async def test_cancel_drops_late_reply(self):
        job = await self.launch()
        await self.cancel()
        await asyncio.wait_for(job, 2)
        await self.cancel()
        self.assertEqual((self.stage(), self.worker.closed, self.worker.late), ("cancelled", 1, 1))

    async def test_cancel_before_completion_write(self):
        original = self.db.complete
        reached, release = threading.Event(), threading.Event()

        def paused(*args):
            reached.set()
            if not release.wait(3):
                raise TimeoutError
            original(*args)

        with patch.object(self.db, "complete", paused):
            job = await self.launch()
            self.worker.reply_gate.set()
            try:
                self.assertTrue(await asyncio.to_thread(reached.wait, 2))
                await self.cancel()
            finally:
                release.set()
            await asyncio.wait_for(job, 2)
        self.assertEqual((self.stage(), self.worker.closed), ("cancelled", 1))

    async def test_cancel_after_completion_commit(self):
        self.worker.close_gate.clear()
        job = await self.launch()
        self.worker.reply_gate.set()
        await asyncio.wait_for(self.worker.closing.wait(), 2)
        await self.cancel()
        self.worker.close_gate.set()
        await asyncio.wait_for(job, 2)
        self.assertEqual(Store(self.db.path).get("a", self.key)["result"], OUTPUT)
        self.assertEqual(self.worker.closed, 1)

    async def test_shutdown_waits_for_submitted_completion(self):
        reached, release = threading.Event(), threading.Event()
        original = self.db.complete

        def paused(*args):
            reached.set()
            if not release.wait(3):
                raise TimeoutError
            original(*args)

        with patch.object(self.db, "complete", paused):
            job = await self.launch()
            self.worker.reply_gate.set()
            try:
                self.assertTrue(await asyncio.to_thread(reached.wait, 2))
                with self.assertRaises(TimeoutError):
                    await self.host.shutdown(timeout=0)
                self.assertEqual(self.stage(), "running")
            finally:
                release.set()
            await self.host.shutdown(timeout=2)
            await job
        self.assertEqual((self.stage(), self.worker.closed), ("completed", 1))

    async def test_shutdown_during_claim_never_starts_worker(self):
        reached, release = threading.Event(), threading.Event()
        original = self.db.claim

        def paused(*args, **kwargs):
            claim = original(*args, **kwargs)
            reached.set()
            if not release.wait(3):
                raise TimeoutError
            return claim

        with patch.object(self.db, "claim", paused):
            job = asyncio.create_task(self.host.run(self.key, lambda: self.worker))
            try:
                self.assertTrue(await asyncio.to_thread(reached.wait, 2))
                with self.assertRaises(TimeoutError):
                    await self.host.shutdown(timeout=0)
            finally:
                release.set()
            await self.host.shutdown(timeout=2)
            await job
        self.assertFalse(self.worker.started.is_set())
        self.assertEqual(self.stage(), "running")

    async def test_worker_deadline_leaves_claim_for_review(self):
        self.worker.start_gate.clear()
        with patch("tools.compat.tasks.WORKER_TIMEOUT", .05):
            with self.assertRaisesRegex(TimeoutError, "worker timed out"):
                await self.host.run(self.key, lambda: self.worker)
        self.assertFalse(self.worker.entered.is_set())
        self.assertEqual((self.stage(), self.worker.closed), ("running", 1))

    async def test_shutdown_during_start(self):
        job = await self.launch(starting=True)
        await self.host.shutdown(timeout=2)
        await job
        self.assertFalse(self.worker.entered.is_set())
        self.assertEqual((self.stage(), self.worker.closed), ("running", 1))

    async def test_shutdown_drops_late_reply_and_denies_admission(self):
        job = await self.launch()
        await asyncio.gather(self.host.shutdown(), self.host.shutdown())
        await job
        self.assertEqual((self.stage(), self.worker.closed, self.worker.late), ("running", 1, 1))
        with self.assertRaises(Draining):
            await self.host.run(self.key, lambda: self.worker)
        denied = await self.host.dispatch(request("tools/call", **GOOD), float("inf"))
        self.assertEqual(denied["error"]["code"], -32000)
        self.assertEqual(self.host.handle(request("tools/call", **GOOD))["error"]["code"], -32000)
        self.assertEqual(len(await self.host.recovery()), 1)

    async def test_shutdown_timeout_and_second_wait(self):
        self.worker.close_gate.clear()
        job = await self.launch()
        await self.cancel()
        await asyncio.wait_for(self.worker.closing.wait(), 2)
        with self.assertRaises(TimeoutError):
            await self.host.shutdown(timeout=0)
        self.assertFalse(job.done())
        self.worker.close_gate.set()
        await self.host.shutdown(timeout=2)
        await job
        self.assertEqual((self.stage(), self.worker.closed), ("cancelled", 1))

    async def test_scheduler_cancelled_twice_during_cleanup(self):
        self.worker.close_gate.clear()
        job = await self.launch()
        job.cancel()
        await asyncio.wait_for(self.worker.closing.wait(), 2)
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await job
        with self.assertRaises(TimeoutError):
            await self.host.shutdown(timeout=0)
        self.worker.close_gate.set()
        await self.host.shutdown(timeout=2)
        self.assertEqual((self.stage(), self.worker.closed), ("running", 1))

    async def test_disconnected_request_still_owned_until_store_returns(self):
        reached, release = threading.Event(), threading.Event()
        original = self.db.cancel

        def pause_cancel(*args):
            reached.set()
            if not release.wait(3):
                raise TimeoutError
            original(*args)

        with patch.object(self.db, "cancel", pause_cancel):
            request_task = asyncio.create_task(self.cancel())
            try:
                self.assertTrue(await asyncio.to_thread(reached.wait, 2))
                request_task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await request_task
                with self.assertRaises(TimeoutError):
                    await self.host.shutdown(timeout=0)
            finally:
                release.set()
            await self.host.shutdown(timeout=2)
        self.assertEqual(self.stage(), "cancelled")


class Overload(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name).resolve() / "jobs.db")
        self.host = Tasks(self.store, "a", [TOOL], lambda *_: True, max_workers=1)
        self.addAsyncCleanup(self.host.shutdown)

    def create(self):
        return self.host.handle(request("tools/call", **GOOD))["result"]["taskId"]

    async def start(self, key, worker):
        job = asyncio.create_task(self.host.run(key, lambda: worker, generation=0))
        await asyncio.wait_for(worker.started.wait(), 2)
        return job

    async def assert_busy(self, key):
        with self.assertRaises(WorkerBusy):
            await self.host.run(key, lambda: self.fail("worker allocated under load"), generation=0)
        await self.assert_generation_zero(key)

    async def assert_generation_zero(self, key):
        entry = next(e for e in await self.host.recovery() if e.task_id == key)
        self.assertEqual((entry.stage, entry.generation), ("queued", 0))

    def test_limits(self):
        self.assertEqual(Tasks(self.store, "a", [TOOL], lambda *_: True).max_workers, 4)
        for limit in [True, False, 0, -1, 9, 1.0, "2", None]:
            with self.assertRaises(ValueError):
                Tasks(self.store, "a", [TOOL], lambda *_: True, max_workers=limit)

    async def test_burst_refused_before_claim(self):
        host = Tasks(self.store, "a", [TOOL], lambda *_: True, max_workers=2)
        self.addAsyncCleanup(host.shutdown)
        workers = []

        def make():
            workers.append(PausedWorker())
            return workers[-1]

        keys = [self.create() for _ in range(12)]
        jobs = [asyncio.create_task(host.run(k, make, generation=0)) for k in keys]
        async with asyncio.timeout(3):
            while len(workers) < 2 or sum(j.done() for j in jobs) < 10:
                await asyncio.sleep(.005)
        self.assertEqual((len(workers), host.workers_in_use), (2, 2))
        rows = await host.recovery()
        self.assertEqual(sum(e.stage == "queued" and e.generation == 0 for e in rows), 10)
        for worker in workers:
            worker.reply_gate.set()
        outcome = await asyncio.gather(*jobs, return_exceptions=True)
        self.assertEqual(sum(isinstance(e, WorkerBusy) for e in outcome), 10)
        self.assertEqual(outcome.count(None), 2)
        self.assertEqual(host.workers_in_use, 0)
        self.assertTrue(all(w.closed == 1 for w in workers))

    async def test_start_call_and_close_hold_same_slot(self):
        first, second = self.create(), self.create()
        worker = PausedWorker()
        worker.start_gate.clear()
        worker.close_gate.clear()
        self.addCleanup(worker.close_gate.set)
        job = await self.start(first, worker)
        await self.assert_busy(second)
        worker.start_gate.set()
        await asyncio.wait_for(worker.entered.wait(), 2)
        await self.assert_busy(second)
        self.store.cancel("a", first)
        await asyncio.wait_for(worker.closing.wait(), 2)
        await self.assert_busy(second)
        waiter = asyncio.create_task(self.host.wait_for_capacity())
        await asyncio.sleep(0)
        self.assertFalse(waiter.done())
        worker.close_gate.set()
        await asyncio.wait_for(asyncio.gather(job, waiter), 2)
        next_worker = PausedWorker()
        next_worker.reply_gate.set()
        await self.host.run(second, lambda: next_worker, generation=0)
        self.assertEqual(self.store.get("a", second)["status"], "completed")
        self.assertEqual((worker.closed, next_worker.closed, self.host.workers_in_use), (1, 1, 0))

    async def test_cancelled_waiter_holds_no_reservation(self):
        first, waiting = self.create(), self.create()
        worker = PausedWorker()
        job = await self.start(first, worker)
        waiter = asyncio.create_task(self.host.wait_for_capacity())
        await asyncio.sleep(0)
        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        self.store.cancel("a", waiting)
        worker.reply_gate.set()
        await job
        with self.assertRaises(Conflict):
            await self.host.run(waiting, lambda: self.fail("cancelled task started"), generation=0)
        self.assertEqual(self.host.workers_in_use, 0)

    async def test_worker_errors_release_capacity_without_replay(self):
        class Broken(PausedWorker):
            async def start(self):
                raise OSError("startup")

        def factory():
            raise OSError("factory")

        broken = Broken()
        for make in [factory, lambda: broken]:
            key = self.create()
            with self.assertRaises(OSError):
                await self.host.run(key, make, generation=0)
            with self.assertRaises(Conflict):
                await self.host.run(key, make, generation=0)
            self.assertEqual(self.host.workers_in_use, 0)
        self.assertEqual(broken.closed, 1)
        good = PausedWorker()
        good.reply_gate.set()
        await self.host.run(self.create(), lambda: good)
        self.assertEqual(good.closed, 1)

    async def test_execution_error_and_stale_generation_release_slots(self):
        class Broken(PausedWorker):
            async def call(self, raw, msg):
                yield b"", {"jsonrpc": "2.0", "id": "wrong", "result": OUTPUT}

        broken = Broken()
        key = self.create()
        with self.assertRaises(ValueError):
            await self.host.run(key, lambda: broken)
        self.assertEqual((broken.closed, self.host.workers_in_use), (1, 0))
        self.assertEqual(self.store.recovery("a")[0].stage, "running")
        second = self.create()
        with self.assertRaises(Conflict):
            await self.host.run(second, lambda: self.fail("stale generation"), generation=1)
        self.assertEqual(self.host.workers_in_use, 0)
        await self.assert_generation_zero(second)

    async def test_approval_wait_does_not_consume_a_worker(self):
        host = Tasks(self.store, "a", [TOOL], lambda *_: True, confirm=True, max_workers=1)
        self.addAsyncCleanup(host.shutdown)
        for _ in range(2):
            key = host.handle(request("tools/call", **GOOD))["result"]["taskId"]
            await host.run(key, lambda: self.fail("unapproved worker"), generation=0)
            self.assertEqual(host.workers_in_use, 0)
            self.assertEqual(self.store.get("a", key)["status"], "input_required")

    async def test_shutdown_wakes_waiter_but_does_not_dispatch(self):
        first, waiting = self.create(), self.create()
        worker = PausedWorker()
        worker.close_gate.clear()
        self.addCleanup(worker.close_gate.set)
        job = await self.start(first, worker)
        waiter = asyncio.create_task(self.host.wait_for_capacity())
        await asyncio.sleep(0)
        with self.assertRaises(TimeoutError):
            await self.host.shutdown(timeout=0)
        with self.assertRaises(Draining):
            await asyncio.wait_for(waiter, 1)
        self.assertEqual(self.host.workers_in_use, 1)
        worker.close_gate.set()
        await self.host.shutdown(timeout=2)
        await job
        self.assertEqual(self.host.workers_in_use, 0)
        self.assertEqual({e.task_id: e.stage for e in await self.host.recovery()},
                         {first: "running", waiting: "queued"})

    async def test_failed_close_stops_new_workers_but_allows_controls(self):
        class Broken(PausedWorker):
            async def close(self):
                raise OSError("unconfirmed cleanup")

        host = Tasks(self.store, "a", [TOOL], lambda *_: True)
        first, waiting = self.create(), self.create()
        broken = Broken()
        broken.reply_gate.set()
        with self.assertRaises(OSError):
            await host.run(first, lambda: broken)
        with self.assertRaises(Draining):
            await host.run(waiting, lambda: self.fail("unsafe reuse"))
        self.assertEqual(host.handle(request("tools/call", **GOOD))["error"]["code"], -32000)
        ack = await host.dispatch(request("tasks/cancel", taskId=waiting), float("inf"))
        self.assertIn("result", ack)
        with self.assertRaisesRegex(RuntimeError, "cleanup"):
            await host.shutdown()

    async def test_dispatch_budget_preserves_both_controls_after_disconnect(self):
        key = self.create()
        loop = asyncio.get_running_loop()
        reached, release = asyncio.Queue(), threading.Event()
        original = self.host.handle

        def hold(msg, expiry):
            loop.call_soon_threadsafe(reached.put_nowait, msg["method"])
            if not release.wait(5):
                raise TimeoutError
            return original(msg, expiry)

        def submit(method, **params):
            return asyncio.create_task(self.host.dispatch(request(method, **params), float("inf")))

        with patch.object(self.host, "handle", hold):
            jobs = [submit("tools/call", **GOOD) for _ in range(6)]
            try:
                for _ in jobs:
                    self.assertEqual(await asyncio.wait_for(reached.get(), 2), "tools/call")
                jobs[0].cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await jobs[0]
                refused = await asyncio.wait_for(submit("tools/call", **GOOD), 1)
                self.assertEqual(refused["error"]["code"], -32000)
                for method in ("tasks/get", "tasks/cancel"):
                    jobs.append(submit(method, taskId=key))
                    self.assertEqual(await asyncio.wait_for(reached.get(), 2), method)
                refused = await asyncio.wait_for(submit("tasks/get", taskId=key), 1)
                self.assertEqual(refused["error"]["code"], -32000)
            finally:
                release.set()
            replies = await asyncio.gather(*jobs[1:])
        self.assertTrue(all("result" in reply for reply in replies))
        self.assertEqual(self.store.get("a", key)["status"], "cancelled")


class QueueOrder(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = 1800000000000
        self.path = Path(temp.name).resolve() / "jobs.db"
        self.store = self.open()

    def open(self):
        return Store(self.path, now=lambda: self.now)

    def create(self, owner="a", ttl=60000):
        return self.store.create(owner, {**GOOD, "confirm": 0}, ttl)["taskId"]

    def test_equal_times_and_clock_rollback_keep_insertion_order(self):
        with patch("tools.compat.store.secrets.token_urlsafe", side_effect=["z", "a", "b"]):
            first, second = self.create(), self.create()
            self.now -= 100
            third = self.create()
        store = self.open()
        claims = [store.claim_next("a") for _ in range(3)]
        self.assertEqual([c.task_id for c in claims], [first, second, third])
        self.assertEqual([c.wait_ms for c in claims], [0, 0, 0])
        self.assertIsNone(store.claim_next("a"))

    def test_reapproval_joins_tail_and_resets_wait(self):
        key = self.create()
        self.store.confirm(self.store.claim_next("a"), "Proceed?", count=2)
        left, right = self.store.get("a", key)["inputRequests"]
        yes = {"action": "accept", "content": {"confirm": True}}
        self.store.update("a", key, {left: yes})
        self.assertIsNone(self.store.claim_next("a"))
        self.now += 1000
        older = self.create()
        self.store.update("a", key, {right: yes})
        later = self.create()
        self.now += 30
        store = self.open()
        with self.assertRaises(Conflict):
            store.claim("a", key, generation=0)
        self.assertEqual(store.claim_next("a").task_id, older)
        approved = store.claim_next("a")
        self.assertEqual((approved.task_id, approved.wait_ms, approved.approved), (key, 30, True))
        self.assertEqual(store.claim_next("a").task_id, later)

    def test_selection_excludes_foreign_expired_cancelled_and_running(self):
        foreign, expired, cancelled = self.create("b"), self.create(ttl=5), self.create()
        running, ready = self.create(), self.create()
        self.store.cancel("a", cancelled)
        self.store.claim("a", running)
        self.now += 5
        self.assertEqual(self.store.claim_next("a").task_id, ready)
        self.assertIsNone(self.store.claim_next("a"))
        self.assertEqual(self.store.claim_next("b").task_id, foreign)
        with self.assertRaises(Missing):
            self.store.get("a", expired)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM prism_ready_v1").fetchone()[0], 0)

    def test_rollback_preserves_position(self):
        first = self.create()
        self.create()
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with self.store.transaction() as db:
                self.store.change(db, self.store.row(db, "a", first), "cancelled")
                raise RuntimeError("rollback")
        self.assertEqual(self.open().claim_next("a").task_id, first)

    def test_upgrade_backfills_only_queued_rows_and_preserves_ties(self):
        first, second, cancelled = self.create(), self.create(), self.create()
        self.store.cancel("a", cancelled)
        with self.store.transaction() as db:
            for event in ("create", "change", "expire"):
                db.execute("DROP TRIGGER prism_ready_" + event)
            db.execute("DROP TABLE prism_ready_v1")
        store = self.open()
        self.assertEqual([store.claim_next("a").task_id for _ in range(2)], [first, second])
        self.assertIsNone(store.claim_next("a"))

    def test_parallel_consumers_claim_distinct_heads(self):
        keys = [self.create() for _ in range(8)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(self.store.claim_next, ["a"] * 12))
        self.assertCountEqual([c.task_id for c in claims if c], keys)
        self.assertEqual(claims.count(None), 4)


class FairScheduler(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = 1800000000000
        self.db = Store(Path(temp.name).resolve() / "jobs.db", now=lambda: self.now)
        self.host = Tasks(self.db, "a", [TOOL], lambda *_: True, max_workers=1)
        self.addAsyncCleanup(self.host.shutdown)

    async def submit(self):
        reply = await self.host.dispatch(request("tools/call", **GOOD), float("inf"))
        return reply["result"]["taskId"]

    async def test_sustained_arrivals_do_not_pass_older_work(self):
        ready = asyncio.Queue()

        def make():
            worker = PausedWorker()
            ready.put_nowait(worker)
            return worker

        keys = [await self.submit() for _ in range(5)]
        scheduler = asyncio.create_task(self.host.run_queue(make))
        async with asyncio.timeout(15):
            for i in range(45):
                worker = await ready.get()
                await worker.entered.wait()
                rows = await self.host.recovery()
                self.assertEqual([e.task_id for e in rows if e.stage == "running"], [keys[i]])
                self.assertEqual(self.host.workers_in_use, 1)
                self.now += 10
                if i < 40:
                    keys.append(await self.submit())
                worker.reply_gate.set()
            while self.db.get("a", keys[-1])["status"] != "completed":
                await asyncio.sleep(.005)
        await self.host.shutdown()
        await scheduler
        self.assertEqual(self.host.queue_stats, dict(claims=45, total_wait_ms=1700,
                                                   max_wait_ms=40, worker_errors=0))
        self.assertEqual(self.host.workers_in_use, 0)

    async def test_exclusive_scheduler_and_shutdown(self):
        first, second = await self.submit(), await self.submit()
        worker = PausedWorker()
        scheduler = asyncio.create_task(self.host.run_queue(lambda: worker))
        await asyncio.wait_for(worker.entered.wait(), 2)
        with self.assertRaises(WorkerBusy):
            await self.host.run(second, lambda: self.fail("bypassed queue"))
        with self.assertRaises(WorkerBusy):
            await self.host.run_queue(lambda: self.fail("duplicate scheduler"))
        await self.host.shutdown()
        await scheduler
        self.assertEqual({e.task_id: e.stage for e in await self.host.recovery()},
                         {first: "running", second: "queued"})
        self.assertEqual(worker.closed, 1)

    async def test_worker_failure_leaves_claim_and_next_runs(self):
        first, second = await self.submit(), await self.submit()
        worker = PausedWorker()
        attempts = []

        def factory():
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("simulated launch failure")
            return worker

        scheduler = asyncio.create_task(self.host.run_queue(factory))
        await asyncio.wait_for(worker.entered.wait(), 2)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.host.queue_stats["worker_errors"], 1)
        self.assertEqual(self.db.get("a", first)["status"], "working")
        self.db.cancel("a", second)
        await self.host.shutdown()
        await scheduler
        self.assertEqual(self.host.queue_stats["claims"], 2)

    async def test_idle_wake_and_cancellation(self):
        worker = PausedWorker()
        scheduler = asyncio.create_task(self.host.run_queue(lambda: worker))
        await asyncio.sleep(.02)
        self.assertFalse(worker.started.is_set())
        await self.submit()
        await asyncio.wait_for(worker.entered.wait(), 2)
        scheduler.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await scheduler
        await self.host.shutdown()
        self.assertEqual((worker.closed, self.host.workers_in_use), (1, 0))
        copy = self.host.queue_stats
        copy["claims"] = 99
        self.assertEqual(self.host.queue_stats["claims"], 1)


class Replies:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []

    async def exchange(self, raw, *, names):
        msg = wire.decode(raw)
        self.calls.append(msg)
        result = next(self.results)
        field = "error" if "code" in result else "result"
        yield wire.encode({"jsonrpc": "2.0", "id": msg["id"], field: result})


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def test_recovery_honors_current_approval_requirements(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "tasks.db"
            prior = Tasks(Store(path), "a", [TOOL], lambda *_: True)
            key = prior.handle(request("tools/call", **GOOD))["result"]["taskId"]
            current = Tasks(Store(path), "a", [TOOL], lambda *_: True, confirm=True)
            entry, = await current.recovery()
            await current.run(key, lambda: self.fail("unexpected execution"), generation=entry.generation)
            self.assertEqual(current.store.get("a", key)["status"], "failed")

    async def test_expiry_during_authorization_never_dispatches(self):
        with TemporaryDirectory() as tmp:
            now = 1800000000000
            db = Store(Path(tmp).resolve() / "tasks.db", now=lambda: now)
            def allow(owner, action, name, args):
                nonlocal now
                if action == "execute":
                    now += 60000
                return True
            host = Tasks(db, "a", [TOOL], allow)
            key = host.handle(request("tools/call", **GOOD))["result"]["taskId"]
            await host.run(key, lambda: self.fail("expired worker started"), generation=0)
            self.assertEqual(await host.recovery(), ())


class Polling(unittest.IsolatedAsyncioTestCase):
    async def test_poll_follows_each_hint_and_preserves_inline_result(self):
        for result in (OUTPUT, {"content": []}):
            peer = Replies(details(pollIntervalMs=75), details("completed", result=result))
            with patch("asyncio.sleep") as sleep:
                reply = await TaskClient(peer).poll({"taskId": "job", "pollIntervalMs": 20})
            self.assertEqual([x.args[0] for x in sleep.await_args_list], [.02, .075])
            self.assertEqual(reply["result"]["result"], result)
            self.assertEqual([msg["method"] for msg in peer.calls], ["tasks/get"] * 2)
            self.assertEqual([msg["id"] for msg in peer.calls], [1, 2])

    async def test_limits_never_cancel_or_retry_mutations(self):
        peer = Replies(details())
        client = TaskClient(peer)
        with self.assertRaises(TimeoutError):
            await client.poll(details(pollIntervalMs=60000), timeout=1)
        self.assertFalse(peer.calls)
        with self.assertRaises(TimeoutError):
            await client.poll(details(pollIntervalMs=0), max_polls=1)
        self.assertEqual([msg["method"] for msg in peer.calls], ["tasks/get"])
        for invalid in (False, -1, "100"):
            with self.assertRaises(ValueError):
                await client.poll(details(pollIntervalMs=invalid))

    async def test_stop_for_host_input_and_rpc_error(self):
        prompt = {"method": "elicitation/create", "params": {
            "message": "Approve?", "mode": "form", "requestedSchema": {"type": "object"}}}
        for result in (details("input_required", inputRequests={"review": prompt}),
                       {"code": -32602, "message": "Unknown"}):
            peer = Replies(result)
            reply = await TaskClient(peer).poll(details(pollIntervalMs=1))
            self.assertIn(result, reply.values())
            self.assertEqual(len(peer.calls), 1)

    async def test_reject_inconsistent_or_unoffered_payloads(self):
        for result in (details(taskId="other"), details(statusMessage=42), details(requestState="opaque"),
                       details("working", result=OUTPUT), details("completed", result=dict(OUTPUT, resultType="task")),
                       details("failed", error={"code": True, "message": "bad"}),
                       details("input_required", inputRequests={}),
                       details("input_required", inputRequests={"x": {"method": "roots/list"}}),
                       details("input_required", inputRequests={"x": {"method": "elicitation/create",
                               "params": {"message": "open", "mode": "url", "requestedSchema": {}}}})):
            with self.assertRaises(ValueError):
                await TaskClient(Replies(result)).request("tasks/get", taskId="job")

    async def test_empty_ack_and_flat_creation_only(self):
        for method in ("tasks/cancel", "tasks/update"):
            with self.assertRaises(ValueError):
                await TaskClient(Replies(details())).request(method, taskId="job")
        for extra in ({"inputRequests": {}}, {"result": OUTPUT}, {"error": {}}, {"requestState": "retry"}):
            with self.assertRaises(ValueError):
                await TaskClient(Replies(details(resultType="task", **extra))).request("tools/call", **GOOD)
