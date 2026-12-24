"""Run opt-in compatibility profiles against an extracted, trusted Rattle runtime."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

from tools import launch
from tools.remote import wire
from tools.remote.workers import Worker
from . import legacy

ROOT = Path(__file__).resolve().parents[2]


async def serve_legacy(binary):
    session = legacy.Server(Worker.example(binary, "--stdio"))
    try:
        while True:
            raw = await asyncio.to_thread(sys.stdin.buffer.readline, wire.LIMIT + 2)
            if not raw:
                break
            wire.require(raw.endswith(b"\n") and len(raw) <= wire.LIMIT + 1)
            try:
                msg = wire.decode(raw[:-1])
            except ValueError:
                reply = legacy.error(None, -32700)
            else:
                async with asyncio.timeout(30):
                    reply = await session.handle(msg)
            if reply is not None:
                sys.stdout.buffer.write(wire.encode(reply) + b"\n")
                sys.stdout.buffer.flush()
    finally:
        await session.close()


async def native(binary):
    ext = "org.example/labels"
    caps = {"extensions": {ext: {"revision": "1"}}}
    for mode in ("--stdio", "--stdio-extensions", "--stdio-deprecated"):
        worker = Worker.example(binary, mode)
        async def send(key, method, settings, fields, log=False):
            meta = {wire.VERSION: wire.REVISION, legacy.CAPS: settings}
            if log:
                meta["io.modelcontextprotocol/logLevel"] = "info"
            msg = {"jsonrpc": "2.0", "id": key, "method": method, "params": {"_meta": meta, **fields}}
            seen = []
            async for _, frame in worker.call(wire.encode(msg), msg):
                if "method" in frame:
                    wire.require(log and frame["method"] == "notifications/message")
                    seen.append(frame)
                else:
                    wire.require(wire.terminal(frame, msg) and len(seen) == int(log))
                    return frame
            raise ValueError("Incomplete reply")
        try:
            await worker.start()
            features = (await send(1, "server/discover", caps, {}))["result"]["capabilities"]
            wire.require(("logging" in features) == (mode == "--stdio-deprecated"))
            response = await send(2, ext + "/read", caps, {"key": "public"})
            if mode == "--stdio-extensions":
                wire.require(features["extensions"] == caps["extensions"] and response["result"]["value"] == {"key": "public"})
                missing = await send(3, ext + "/read", {}, {"key": "public"})
                wire.require(missing["error"]["code"] == -32021)
            else:
                wire.require("extensions" not in features and response["error"]["code"] == -32601)
            if mode == "--stdio-deprecated":
                fields = {"name": "stock.lookup", "arguments": {"sku": "A17"}}
                offered = {"roots": {}, "sampling": {}}
                paused = (await send(4, "tools/call", offered, fields))["result"]
                wire.require(paused["resultType"] == "input_required")
                answers = {}
                for key, question in paused["inputRequests"].items():
                    if question["method"] == "roots/list":
                        answers[key] = {"roots": []}
                    else:
                        wire.require(question["method"] == "sampling/createMessage")
                        answers[key] = {"role": "assistant", "model": "fixture",
                                        "content": {"type": "text", "text": "Reviewed"}}
                fields.update(inputResponses=answers, requestState=paused["requestState"])
                done = await send(5, "tools/call", offered, fields, log=True)
                wire.require(done["result"]["structuredContent"]["units"] == 7)
        finally:
            await worker.close()
    print("Rattle registry, disabled routes, roots, reviewed sampling and opt-in logging passed.", flush=True)


async def durable(binary):
    from tempfile import TemporaryDirectory
    from tools.remote.fixture import CLIENT, SUBJECT, issuer
    from tools.remote.auth import Login
    from tools.remote.server import serve
    from tools.remote.client import Remote
    from tools.remote.workers import Pool
    from .store import Store
    from .tasks import Tasks, TaskClient, ID

    with TemporaryDirectory() as work:
        db = Path(work).resolve() / "jobs.db"
        def allow(owner, action, target, args):
            return owner == SUBJECT and (action.startswith("tasks/") or
                                          (target == "stock.lookup" and args == {"sku": "A17"}))
        tasks = Tasks(Store(db), SUBJECT, ["stock.lookup"], allow, confirm=True)
        pool = Pool(lambda counts: Worker.example(binary, "--stdio", counts))
        async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy, tasks=tasks) as base:
            mock.resource = base + "/mcp"
            auth = Login(base, mock.base, mock.trust, CLIENT, mock.callback)
            token = await auth.finish(await mock.consent(auth))
            client = TaskClient(Remote(base, tls=mock.trust, token=token))
            discovery = await client.request("server/discover")
            wire.require(discovery["result"]["capabilities"]["extensions"][ID] == {})
            call = dict(name="stock.lookup", arguments={"sku": "A17"})
            created = (await client.request("tools/call", **call))["result"]
            wire.require(created["resultType"] == "task" and created["status"] == "working")
            key = created["taskId"]
            tasks.store = Store(db)
            starts = []
            def worker():
                starts.append(1)
                return Worker.example(binary, "--stdio")
            await tasks.run(key, worker)
            await asyncio.sleep(created["pollIntervalMs"] / 1000)
            paused = (await client.request("tasks/get", taskId=key))["result"]
            wire.require(paused["status"] == "input_required" and not starts)
            field, = paused["inputRequests"]
            answer = {"action": "accept", "content": {"confirm": True}}
            reply = await client.request("tasks/update", taskId=key, inputResponses={field: answer})
            wire.require(reply["result"] == {"resultType": "complete"})
            await tasks.run(key, worker)
            await asyncio.sleep(paused["pollIntervalMs"] / 1000)
            result = (await client.request("tasks/get", taskId=key))["result"]
            wire.require(result["status"] == "completed" and result["result"]["structuredContent"]["units"] == 7)
            key = (await client.request("tools/call", **call))["result"]["taskId"]
            reply = await client.request("tasks/cancel", taskId=key)
            wire.require(reply["result"] == {"resultType": "complete"} and starts == [1])
            wire.require(Store(db).get(SUBJECT, key)["status"] == "cancelled")
        print("Protected Tasks creation, database reopen, confirmation, worker, polling and cancellation passed.")


async def peers(runtime):
    script = str(ROOT / "tools/peer/legacy.mjs")
    proc = await asyncio.create_subprocess_exec("node", script, "client", sys.executable, str(runtime), cwd=ROOT)
    try:
        async with asyncio.timeout(45):
            wire.require(await proc.wait() == 0)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    client = legacy.Client(lambda: Worker(["node", script, "server"]))
    try:
        await client.connect(legacy.REVISION)
        tools = await client.request("tools/list")
        wire.require(tools["result"]["tools"][0]["name"] == "example")
        reply = await client.request("tools/call", name="example", arguments={})
        wire.require(reply["result"]["content"][0]["text"] == "reviewed")
    finally:
        await client.close()
    print("Legacy client passed initialization, tools/list and tools/call against the official server.")


async def run(args):
    runtime = args.runtime.resolve()
    binary = launch.checked_files(runtime)[launch.BINARY]
    if args.legacy_stdio:
        await serve_legacy(binary)
        return
    drills = {}
    async with asyncio.timeout(120):
        await native(binary)
        if args.tasks:
            from . import cancellation, fairness, overload, recovery
            await durable(binary)
            drills["recovery"] = await recovery.check(binary)
            print("Six protected Tasks hosts passed restart, interrupted commit, reconciliation and expiry.")
            drills["cancellation"] = await cancellation.check(binary)
            print("Protected cancellation and shutdown races passed. Four worker processes reaped.")
            drills["overload"] = await overload.check(binary)
            print("Deferred worker limit, queued overload, polling, cancellation and replacement passed.")
            drills["fairness"] = await fairness.check(binary)
            print("FIFO claim order, queue delay, cancellation and expiry under sustained arrivals passed.")
        if args.peer:
            await peers(runtime)
    digest = hashlib.sha256(binary).hexdigest()
    print("Runtime SHA-256", digest)
    return digest, drills


def main(args):
    if not (args.peer and args.tasks):
        asyncio.run(run(args))
        return
    import unittest
    out = ROOT / "build/compat-evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    paths = [*Path(__file__).parent.glob("*.py"), *(ROOT / "tools/remote").glob("*.py"),
             ROOT / "tools/compat/pins.json", ROOT / "tools/launch.py", ROOT / "tools/peer/legacy.mjs",
             ROOT / "tools/peer/package-lock.json", ROOT / "tools/remote/requirements.txt"]
    def inputs():
        return {p.resolve().relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    snapshot = inputs()
    counts = {}
    for group in ("legacy", "tasks"):
        tests = unittest.defaultTestLoader.loadTestsFromName("tools.compat.test_" + group)
        result = unittest.TextTestRunner().run(tests)
        wire.require(result.wasSuccessful() and not result.skipped and result.testsRun)
        counts[group] = result.testsRun
    digest, drills = asyncio.run(run(args))
    wire.require(inputs() == snapshot)
    report = {"executable_sha256": digest, **drills, "unit_tests": counts, "inputs": snapshot,
              "pins": json.loads((ROOT / "tools/compat/pins.json").read_text()),
              "live": ["labels revision 1", "disabled paths", "roots, sampling and logging",
                       "protected tasks with SQLite", "official legacy client", "official legacy server"]}
    out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print("Wrote build/compat-evidence.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--tasks", action="store_true", help="include protected Tasks, recovery, cancellation, overload and FIFO drills")
    parser.add_argument("--peer", action="store_true", help="include both official legacy stdio peers")
    parser.add_argument("--legacy-stdio", action="store_true", help="serve the tools-only 2025-11-25 adapter")
    options = parser.parse_args()
    if options.legacy_stdio and (options.tasks or options.peer):
        parser.error("--legacy-stdio is a separate profile")
    main(options)
