"""Per-operation stdio workers. No HTTP headers or access tokens on the pipe."""
import asyncio
import contextlib
import time
from collections import Counter

from tools import launch
from .wire import LIMIT, decode, encode, line, require

MODES = ("--check-add", "--check-meta", "--check-offline", "--check-headers", "--check-custom",
         "--check-invalid", "--check-rounds", "--check-auth", "--stdio-conformance", "--stdio-task-peer", "--stdio-extensions", "--stdio-deprecated", "--stdio", "--stdio-peer",
         "--stdio-interactions", "--stdio-test", "--stdio-wait", "--client", "--client-interactions", "--client-cancel", "--client-peer-discovery-first")


class Worker:
    def __init__(self, argv, bootstrap=b"", counts=None):
        self.argv = argv
        self.bootstrap = bootstrap
        self.counts = counts if counts is not None else Counter()
        self.process = None
        self.active = None
        self.spawning = None

    @classmethod
    def example(cls, binary, mode, counts=None):
        require(mode in MODES)
        cmd = launch.command(binary)
        suffix = "exec /tmp/stock --stdio"
        require(cmd[-1].endswith(suffix))
        # The attached Docker CLI may disconnect before a fixture exits.
        deadline = "timeout -s KILL 30 " if mode.startswith("--check-") else ""
        cmd[-1] = cmd[-1].removesuffix(suffix) + f"exec {deadline}/tmp/stock {mode}"
        return cls(cmd, binary, counts)

    async def start(self):
        pipe = asyncio.subprocess.PIPE
        self.spawning = asyncio.create_task(asyncio.create_subprocess_exec(
            *self.argv, stdin=pipe, stdout=pipe, stderr=pipe, limit=LIMIT + 1))
        await asyncio.shield(self.spawning)
        self.attach()
        if self.bootstrap:
            await self.write(self.bootstrap)

    def attach(self):
        self.process = self.spawning.result()
        self.diagnostics = asyncio.create_task(self.drain())

    async def drain(self):
        # Only count exact synthetic markers. Do not retain arbitrary logs.
        for _ in range(256):
            row = await self.process.stderr.readline()
            if not row:
                return
            if row in (b"stock-handler-entry\n", b"interaction-entry\n"):
                self.counts["entered"] += 1
            if row == b"stock-handler-stopped\n":
                self.counts["stopped"] += 1
        if self.process.returncode is None:
            self.process.kill()

    async def write(self, data):
        self.process.stdin.write(data)
        await self.process.stdin.drain()

    async def receive(self):
        row = await self.process.stdout.readline()
        if not row:
            return None
        require(row.endswith(b"\n") and len(row) <= LIMIT + 1)
        return row[:-1]

    async def call(self, raw, request):
        self.active = request["id"]
        await self.write(line(raw) + b"\n")
        while True:
            row = await self.receive()
            require(row)
            msg = decode(row)
            if "method" not in msg:
                self.active = None
            yield row, msg
            if self.active is None:
                return

    async def close(self):
        if self.process is None:
            if self.spawning is None:
                return
            try:
                await self.spawning
            except OSError:
                return
            self.attach()
        p = self.process
        try:
            async with asyncio.timeout(2):
                if self.active is not None and p.returncode is None:
                    with contextlib.suppress(ConnectionError):
                        await self.write(encode({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                                 "params": {"requestId": self.active}}) + b"\n")
                p.stdin.close()
                while await p.stdout.read(65536):
                    pass
                await p.wait()
        except (TimeoutError, ConnectionError):
            if p.returncode is None:
                p.kill()
            await p.wait()
        finally:
            await asyncio.gather(self.diagnostics, return_exceptions=True)


class Busy(Exception):
    pass


class Stale(Exception):
    pass


def key(params):
    keys = [(k, params[k]) for k in ("cursor", "requestState") if k in params]
    if not keys:
        return None
    if len(keys) != 1 or not isinstance(keys[0][1], str):
        raise Stale
    return keys[0]


class Pool:
    """One principal. The optional reserve lets held state coexist with active work."""
    def __init__(self, factory, capacity=4, *, continuation_slots=0):
        require(type(capacity) is int and type(continuation_slots) is int
                and 1 <= capacity <= 8 and 0 <= continuation_slots <= 8 - capacity)
        self.limit = capacity + continuation_slots
        self.factory, self.capacity = factory, capacity
        self.held = {}
        self.live = set()
        self.closing = set()
        self.waiting = set()
        self.draining = False
        self.bound = False
        self.counts = Counter()

    def bind(self):
        require(not self.bound and not self.draining)
        self.bound = True

    @property
    def active(self):
        return len(self.live) - len(self.held) - len(self.closing)

    def measure(self):
        for name, value in (("live", len(self.live)), ("held", len(self.held)),
                            ("closing", len(self.closing)),
                            ("active", self.active)):
            self.counts["peak_" + name] = max(value, self.counts["peak_" + name])

    def retire(self, worker):
        async def close():
            try:
                await worker.close()
            finally:
                self.live.discard(worker)
                self.closing.discard(asyncio.current_task())
        task = asyncio.create_task(close())
        self.closing.add(task)
        self.measure()
        return task

    def discard(self, handle):
        worker, timer, _ = self.held.pop(handle)
        timer.cancel()
        return self.retire(worker)

    def reclaimable(self):
        return bool(self.closing - self.waiting) or any(k == "cursor" for k, _ in self.held)

    async def room(self):
        # At most one waiter per retiring worker. Prefer a closing child over
        # invalidating the oldest idle read cursor. Never evict requestState.
        task = next(iter(self.closing - self.waiting), None)
        if task is None:
            cursor = next((h for h in self.held if h[0] == "cursor"), None)
            if cursor is None:
                raise Busy
            task = self.discard(cursor)
            self.counts["reclaimed_cursors"] += 1
        self.waiting.add(task)
        try:
            async with asyncio.timeout(3):
                await asyncio.shield(task)
        except TimeoutError:
            raise Busy from None
        finally:
            self.waiting.discard(task)
        if self.draining or self.active >= self.capacity or len(self.live) >= self.limit:
            raise Busy

    @contextlib.asynccontextmanager
    async def lease(self, request, expires):
        if self.draining:
            raise Busy
        handle = key(request["params"])
        if handle is not None and handle not in self.held:
            raise Stale
        if self.active >= self.capacity:
            raise Busy
        if handle is None:
            if expires <= time.time():
                raise Stale
            if len(self.live) >= self.limit:
                await self.room()
            worker = self.factory(self.counts)
            self.live.add(worker)
            self.counts["started"] += 1
        else:
            worker, timer, original_expiry = self.held.pop(handle)
            timer.cancel()
            expires = min(expires, original_expiry)
        self.measure()
        keep = False
        try:
            if expires <= time.time():
                raise Stale
            async with asyncio.timeout(min(30, expires - time.time())):
                if handle is None:
                    await worker.start()
                outcome = {}
                yield worker, outcome
                for field, name in (("nextCursor", "cursor"), ("requestState", "requestState")):
                    if field in outcome:
                        token = outcome[field]
                        require(isinstance(token, str) and (name, token) not in self.held)
                        lifetime = min(60 if name == "cursor" else 120, expires - time.time())
                        if not self.draining and lifetime > 0:
                            timer = asyncio.get_running_loop().call_later(lifetime, self.discard, (name, token))
                            self.held[(name, token)] = (worker, timer, expires)
                            self.measure()
                            keep = True
                        break
        finally:
            if not keep:
                self.retire(worker)

    async def close(self):
        self.draining = True
        for handle in list(self.held):
            self.discard(handle)
        if self.closing:
            await asyncio.gather(*tuple(self.closing))


def conformance_pool(binary):
    # Some probes intentionally leave a challenge unanswered. Keep the same
    # four-call limit with space for up to four additional idle continuations.
    return Pool(lambda counts: Worker.example(binary, "--stdio-conformance", counts),
                capacity=4, continuation_slots=4)


class Replicas:
    """Two independent worker pools behind one edge. Never retry admitted work."""
    def __init__(self, first, second):
        require(first is not second)
        self.pools = (first, second)
        self.turn = 0
        self.draining = False
        self.counts = Counter()

    def bind(self):
        for pool in self.pools:
            pool.bind()

    def lease(self, request, expires):
        handle = key(request["params"])
        if handle is not None:
            owners = [p for p in self.pools if handle in p.held and not p.draining]
            if len(owners) != 1:
                raise Stale
            return owners[0].lease(request, expires)
        for reclaim in (False, True):
            for i in (self.turn, 1 - self.turn):
                pool = self.pools[i]
                if (not pool.draining and pool.active < pool.capacity
                        and (len(pool.live) < pool.limit or (reclaim and pool.reclaimable()))):
                    self.turn = 1 - i
                    return pool.lease(request, expires)
        raise Busy

    async def close(self):
        self.draining = True
        await asyncio.gather(*(p.close() for p in self.pools))
