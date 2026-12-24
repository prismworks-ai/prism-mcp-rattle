"""Protected restart drill with a synthetic clock and a disposable SQLite file."""
import asyncio
import multiprocessing
import os
import socket
import ssl
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import trustme
from cryptography.hazmat.primitives import serialization

from tools.remote.auth import Policy
from tools.remote.client import HTTPFailure, Remote
from tools.remote.fixture import CLIENT, SUBJECT, issuer
from tools.remote.server import _serve_bound
from tools.remote.wire import require
from tools.remote.workers import Pool, Worker
from .store import Conflict, Store
from .tasks import TaskClient, Tasks

CALL = {"name": "stock.lookup", "arguments": {"sku": "A17"}}
YES = {"action": "accept", "content": {"confirm": True}}
INTERRUPTED = 73


class CountedWorker(Worker):
    """Drain the actual Rattle entry marker before the simulated host crash."""
    async def call(self, raw, request):
        async for row, frame in super().call(raw, request):
            if "result" in frame:
                await self.close()
            yield row, frame

    async def close(self):
        if not getattr(self, "closed", False):
            await super().close()
            self.closed = True


async def _host(pipe, sock, cert, policy, binary, path, now, interrupt):
    counts = Counter()

    class TestStore(Store):
        def change(self, con, row, stage, payload=None, approved=False):
            super().change(con, row, stage, payload, approved)
            if interrupt and stage == "completed":
                # The handler returned, but the SQLite transaction has not committed.
                # Preserve the observed answer outside the store for reconciliation.
                pipe.send(("interrupted", row["id"], payload, counts["entered"]))
                os._exit(INTERRUPTED)

    def allow(owner, action, target, args):
        return owner == SUBJECT and (action.startswith("tasks/") or
                                     (target == CALL["name"] and args == CALL["arguments"]))

    store = TestStore(path, now=lambda: now, capacity=4)
    tasks = Tasks(store, SUBJECT, [CALL["name"]], allow, confirmations={CALL["name"]: 2})
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    cert.configure_cert(tls)
    pool = Pool(lambda stats: Worker.example(binary, "--stdio-test", stats))
    async with _serve_bound(pool, sock, tls=tls, policy=policy, tasks=tasks):
        # Explicit scheduler decision for this fixture only. No retries.
        before = await tasks.recovery()
        for entry in before:
            if entry.stage == "queued":
                await tasks.run(entry.task_id, lambda: CountedWorker.example(binary, "--stdio-test", counts),
                                generation=entry.generation)
        pipe.send(("ready", before, counts["entered"]))
        require(await asyncio.to_thread(pipe.poll, 30) and pipe.recv() == "stop")
    require(not pool.counts["entered"])


def _child(*args):
    asyncio.run(_host(*args))


@asynccontextmanager
async def _restart(args, now, counts, *, interrupt=False):
    # Spawn a new interpreter. No in-memory task state or SQLite connection survives.
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    with parent, child:
        process = context.Process(target=_child, args=(child, *args, now, interrupt))
        process.start()
        child.close()
        try:
            require(await asyncio.to_thread(parent.poll, 40))
            message = parent.recv()
            if interrupt:
                require(message[0] == "interrupted")
            else:
                require(message[0] == "ready")
            counts.append(message[-1])
            yield message
            if not interrupt:
                parent.send("stop")
            await asyncio.to_thread(process.join, 5)
            require(process.exitcode == (INTERRUPTED if interrupt else 0))
        finally:
            if process.is_alive():
                process.kill()
                await asyncio.to_thread(process.join, 5)
            process.close()


async def check(binary):
    """Keep the issuer, resource, principal and data directory stable across hosts."""
    with TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"https://127.0.0.1:{sock.getsockname()[1]}"
        path = Path(tmp).resolve() / "recovery.db"
        async with issuer() as mock:
            mock.resource = base + "/mcp"
            ca = trustme.CA()
            ca.configure_trust(mock.trust)
            key = mock.policy.public_key.public_bytes(serialization.Encoding.PEM,
                                                      serialization.PublicFormat.SubjectPublicKeyInfo)
            policy = Policy(mock.base, key, CLIENT, SUBJECT)
            args = (sock, ca.issue_cert("127.0.0.1"), policy, binary, path)
            now = int(time.time()) * 1000

            def client(**claims):
                return TaskClient(Remote(base, tls=mock.trust, token=mock.sign(**claims)))

            return await _exercise(args, now, path, client)


async def _exercise(args, now, path, client):
    async def create(peer):
        return (await peer.request("tools/call", **CALL))["result"]["taskId"]

    async def get(key):
        return (await owner.request("tasks/get", taskId=key))["result"]

    async def answer(key, fields):
        reply = await owner.request("tasks/update", taskId=key, inputResponses={k: YES for k in fields})
        require(reply["result"] == {"resultType": "complete"})

    counts = []
    owner = client()
    async with _restart(args, now, counts) as (_, before, entries):
        require(not before and entries == 0)
        waiting, running, cancelled = [await create(owner) for _ in range(3)]
        await owner.request("tasks/cancel", taskId=cancelled)
        expired = await create(client(exp=now // 1000 + 30))
        require((await get(expired))["ttlMs"] == 30000)

    # Advance the store clock only. A fresh credential cannot extend the original TTL.
    later = now + 30000
    async with _restart(args, later, counts) as (_, before, entries):
        require(entries == 0 and {e.task_id: e.stage for e in before} == {
            waiting: "queued", running: "queued", cancelled: "cancelled"})
        unknown = (await owner.request("tasks/get", taskId="unknown"))["error"]
        require(unknown["code"] == -32602 and (await owner.request("tasks/get", taskId=expired))["error"] == unknown)
        first, last = (await get(waiting))["inputRequests"]
        await answer(waiting, [first])
        await answer(running, (await get(running))["inputRequests"])
        try:
            await client(sub="other").request("tasks/get", taskId=waiting)
        except HTTPFailure as exc:
            require(exc.status == 401)
        else:
            raise ValueError("Foreign identity accepted")

    async with _restart(args, later, counts, interrupt=True) as (_, key, observed, entries):
        require(key == running and entries == 1 and observed["structuredContent"] == {"units": 7})

    async with _restart(args, later, counts) as (_, before, entries):
        require(entries == 0 and {e.task_id: e.stage for e in before} == {
            waiting: "input_required", running: "running", cancelled: "cancelled"})
        require((await get(running))["status"] == "working")
        require(list((await get(waiting))["inputRequests"]) == [last])
        await answer(waiting, [last])
        # Supervisor independently observed the result on the private pipe.
        store = Store(path, now=lambda: later)
        require(not store.recovery("other"))
        generation = next(e.generation for e in before if e.task_id == running)
        try:
            store.claim(SUBJECT, running)
        except Conflict:
            pass
        else:
            raise ValueError("Interrupted work could be claimed again")
        store.reconcile(SUBJECT, running, generation, result=observed)

    async with _restart(args, later, counts) as (_, before, entries):
        require(entries == 1 and {e.task_id: e.stage for e in before} == {
            waiting: "queued", running: "completed", cancelled: "cancelled"})
        require((await get(waiting))["result"] == observed)
        require((await get(running))["result"] == observed)
        require((await get(cancelled))["status"] == "cancelled")

    async with _restart(args, now + 60000, counts) as (_, before, entries):
        require(entries == 0 and not before)
        for key in (waiting, running, cancelled):
            require((await owner.request("tasks/get", taskId=key))["error"] == unknown)
        # The full original capacity is usable again.
        reclaimed = len({await create(owner) for _ in range(4)})
        require(reclaimed == 4)
    return {"handler_entries_by_host": counts, "reclaimed_slots": reclaimed}
