"""Exercise an extracted runtime on loopback or serve its synthetic catalog."""
import argparse
import asyncio
import hashlib
import json
import platform
import sys
import unittest
from importlib.metadata import version
from pathlib import Path

from tools import launch
from .auth import Login
from .client import HTTPFailure, Remote
from .fixture import CLIENT, MIRROR, conformance_host, issuer, one, request
from .server import serve
from .wire import require
from .workers import Pool, Replicas, Worker, conformance_pool


async def peer(base):
    script = Path(__file__).resolve().parents[1] / "peer/remote.mjs"
    proc = await asyncio.create_subprocess_exec("node", str(script), base + "/mcp")
    try:
        async with asyncio.timeout(30):
            require(await proc.wait() == 0)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def reverse(binary):
    script = Path(__file__).resolve().parents[1] / "peer/remote-server.mjs"
    proc = await asyncio.create_subprocess_exec("node", str(script), stdout=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(25):
            base = (await proc.stdout.readline()).decode().strip()
            await Remote(base).bridge(Worker.example(binary, "--client-cancel"))
            require(await proc.wait() == 0)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    print("Rattle client cancelled the official HTTP server and completed fresh discovery.")


async def wait_idle(pool):
    async with asyncio.timeout(5):
        while pool.live:
            await asyncio.sleep(.02)


async def drills(make, binary):
    a, b = make("--stdio-interactions", 1), make("--stdio-interactions", 1)
    replicas = Replicas(a, b)
    async with issuer() as mock, serve(replicas, tls=mock.tls, policy=mock.policy) as base:
        mock.resource = base + "/mcp"
        login = Login(base, mock.base, mock.trust, CLIENT, mock.callback)
        token = await login.finish(await mock.consent(login))
        remote = Remote(base, tls=mock.trust, token=token)
        await remote.bridge(Worker.example(binary, "--client-interactions"))
        await asyncio.gather(wait_idle(a), wait_idle(b))
        require(a.counts["entered"] == 1 and b.counts["entered"] == 0)
        print("Protected TLS, issuer discovery, PKCE, two input rounds and SSE passed.", flush=True)

        def ask(i):
            msg = request(ident=i)
            msg["params"]["_meta"]["io.modelcontextprotocol/clientCapabilities"] = {
                "elicitation": {"form": {}, "url": {}}}
            return msg

        # Keep the admitted workers occupied with state until the drill releases them.
        async def submit(i):
            try:
                result = await one(remote, ask(i))
                return result["result"]["requestState"]
            except HTTPFailure as error:
                require(error.status == 503)
                return None

        replies = await asyncio.gather(*(submit(i) for i in range(12)))
        require(sum(x is not None for x in replies) == 2 and replicas.counts["busy"] == 10)
        require(len(a.held) == len(b.held) == 1)
        _, lost = next(iter(a.held))
        await a.close()
        retry = ask(21)
        retry["params"]["requestState"] = lost
        require((await one(remote, retry))["error"]["code"] == -32602)
        require(b.counts["entered"] == 0 and b.counts["started"] == 2)
        # Discard the second pending operation before opening fresh work on B.
        b.discard(next(iter(b.held)))
        await wait_idle(b)
        require("result" in await one(remote, request("server/discover", "after-failover")))
        await wait_idle(b)
        require(b.counts["started"] == 3 and not a.live)
    require(not a.live and not b.live)
    print("Two pools admitted 2 of 12, rejected 10, lost state failed closed, fresh discovery reached B.")


ROOT = Path(__file__).resolve().parents[2]


def snapshot():
    paths = [*Path(__file__).parent.glob("*.py"), *(ROOT / "tools/remote").glob("requirements.*"),
             ROOT / "tools/launch.py", ROOT / "tools/peer/remote.mjs", ROOT / "tools/peer/remote-server.mjs",
             ROOT / "tools/peer/package-lock.json"]
    files = {path.resolve().relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in paths}
    return dict(inputs=files, python=platform.python_version(),
                packages={name: version(name) for name in ("aiohttp", "authlib", "cryptography", "PyJWT", "trustme")})


async def run(args):
    binary = launch.checked_files(args.runtime.resolve())[launch.BINARY]

    def make(mode, capacity=4):
        return Pool(lambda counts: Worker.example(binary, mode, counts), capacity)

    if args.serve or args.serve_conformance:
        pool = conformance_pool(binary) if args.serve_conformance else make("--stdio-peer")
        host = conformance_host if args.serve_conformance else serve
        async with host(pool, port=args.port) as base:
            print(base + "/mcp", flush=True)
            await asyncio.Event().wait()
        return
    digest = hashlib.sha256(binary).hexdigest()
    print("Runtime SHA-256", digest, flush=True)
    async with serve(make("--stdio-peer")) as base:
        await Remote(base).bridge(Worker.example(binary, "--client"))
    print("Rattle client and server passed progress, discovery, paging and synchronous operations.", flush=True)
    pool = make("--stdio-wait")
    async with serve(pool) as base:
        await Remote(base).bridge(Worker.example(binary, "--client-cancel"))
    require(pool.counts["entered"] == pool.counts["stopped"] == pool.counts["disconnects"] == 1)
    require(not pool.live)
    print("HTTP disconnect stopped the waiting Rattle handler.", flush=True)
    await drills(make, binary)
    if args.peer:
        pool = make("--stdio-interactions")
        async with serve(pool) as base:
            await peer(base)
        require(pool.counts["entered"] == 1 and not pool.live)
        await reverse(binary)
    pool = make("--stdio")
    async with serve(pool, schemas={"stock.lookup": MIRROR}) as base:
        remote = Remote(base)
        require((await one(remote, request("not/supported")))["error"]["code"] == -32601)
        require((await one(remote, request("tools/call")))["error"]["code"] == -32020)
        await one(remote, request("tools/list"))
        require("mcp-param-region" in remote.plans["stock.lookup"])
        require((await one(remote, request()))["result"]["structuredContent"]["units"] == 7)
    require(not pool.live)
    print("Stock-only restart passed discovery of the mirror, mismatch rejection and authorized call.")
    return digest


def main(args):
    if not args.peer:
        asyncio.run(run(args))
        return
    report = ROOT / "build/remote-evidence.json"
    report.parent.mkdir(exist_ok=True)
    report.unlink(missing_ok=True)
    before = snapshot()
    suite = unittest.defaultTestLoader.loadTestsFromName("tools.remote.test_remote")
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        sys.exit("Remote boundary checks failed")
    digest = asyncio.run(run(args))
    require(snapshot() == before)
    before.update(executable_sha256=digest, revision="2026-07-28", boundary_tests=result.testsRun,
                  profile="synthetic loopback", typescript="2.6.0", checks=[
                      "Rattle synchronous methods, paging and progress", "disconnect stopped handler",
                      "TLS and authorization code with PKCE", "two approvals and subscription close",
                      "two pools, overload, lost state and failover", "stock restart and header mirrors",
                      "official client interactions", "official server cancellation"])
    report.write_text(json.dumps(before, sort_keys=True, indent=2) + "\n")
    print("Wrote build/remote-evidence.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="trusted extracted Linux amd64 preview directory")
    parser.add_argument("--port", type=int, default=0, help="loopback port for --serve, default ephemeral")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--serve", action="store_true", help="serve the unauthenticated synthetic peer locally")
    group.add_argument("--serve-conformance", action="store_true", help="serve synthetic referee fixtures locally")
    group.add_argument("--peer", action="store_true", help="also check the official TypeScript peers")
    try:
        main(parser.parse_args())
    except KeyboardInterrupt:
        pass
