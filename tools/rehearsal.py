"""Exercise an old, current, then old stock executable on a fresh loopback host."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import time

from tools import launch
from tools.remote.client import Remote
from tools.remote.fixture import one, request
from tools.remote.server import serve
from tools.remote.wire import require
from tools.remote.workers import Pool, Worker


async def phase(binary, batches):
    pool = Pool(lambda counts: Worker.example(binary, "--stdio", counts), capacity=3)
    durations = []
    async with serve(pool) as base:
        remote = Remote(base)
        async def submit(batch, index, sku):
            start = time.monotonic()
            key = batch * 3 + index
            frame = await one(remote, request(ident=key, arguments={"sku": sku}))
            require(frame["id"] == key)
            if index == 0:
                require(frame["result"]["structuredContent"] == {"units": 7})
            elif index == 1:
                require(frame["result"]["isError"] is True)
            else:
                require(frame["error"]["code"] == -32602)
            durations.append(time.monotonic() - start)

        for batch in range(batches):
            async with asyncio.TaskGroup() as group:
                for index, sku in enumerate(("A17", 17, "B42")):
                    group.create_task(submit(batch, index, sku))
            async with asyncio.timeout(5):
                while pool.live:
                    await asyncio.sleep(.01)
            require(not pool.held)
    require(not pool.live and not pool.held and not pool.counts["busy"])
    require(pool.counts["started"] == len(durations) == batches * 3)
    return dict(binary=hashlib.sha256(binary).hexdigest(), requests=len(durations),
                batches=batches, p95_ms=round(sorted(durations)[(95 * len(durations) - 1) // 100] * 1000))


async def run(previous, candidate, batches):
    old, new = [launch.checked_files(p.resolve())[launch.BINARY] for p in (previous, candidate)]
    require(old != new and 1 <= batches <= 200)
    async with asyncio.timeout(600):
        return {"previous": await phase(old, 1), "candidate": await phase(new, batches),
                "rollback": await phase(old, 1)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--batches", type=int, default=40, help="1–200 batches of three concurrent requests")
    args = parser.parse_args()
    report = Path(__file__).resolve().parents[1] / "build/rehearsal.json"
    report.parent.mkdir(exist_ok=True)
    report.unlink(missing_ok=True)
    data = asyncio.run(run(args.previous, args.candidate, args.batches))
    report.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(report.read_text(encoding="utf-8"))
