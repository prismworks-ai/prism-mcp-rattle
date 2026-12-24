"""Exercise the optional Python Tasks client against the locked TypeScript server."""
import asyncio
import hashlib
import json
from pathlib import Path
import secrets
import ssl

import trustme

from .compat.tasks import ID, TaskClient
from .remote import wire
from .remote.client import Remote
from .remote.fixture import one, request
from .remote.wire import require

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "build/task-client-peer.json"
SERVER = ROOT / "tools/peer/task-server.mjs"


async def run():
    ca = trustme.CA()
    cert = ca.issue_cert("127.0.0.1")
    trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ca.configure_trust(trust)
    tokens = [secrets.token_urlsafe(32) for _ in range(2)]
    # Ephemeral test material only. No credentials in argv, files or reports.
    config = {"tokens": tokens, "cert": cert.cert_chain_pems[0].bytes().decode(),
              "key": cert.private_key_pem.bytes().decode()}
    pipe = asyncio.subprocess.PIPE
    proc = await asyncio.create_subprocess_exec("node", str(SERVER), stdin=pipe, stdout=pipe)
    try:
        async with asyncio.timeout(30):
            proc.stdin.write(wire.encode(config) + b"\n")
            await proc.stdin.drain()
            base = (await proc.stdout.readline()).decode().strip()
            require(base.startswith("https://127.0.0.1:"))
            owner, foreign = [TaskClient(Remote(base, tls=trust, token=token)) for token in tokens]
            checks = await exercise(owner, foreign)
            proc.stdin.write(b"stop\n")
            await proc.stdin.drain()
            proc.stdin.close()
            counters = json.loads(await proc.stdout.readline())
            require(await proc.wait() == 0)
            return checks, counters
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def exercise(owner, foreign):
    checks = []

    async def create(name):
        task = (await owner.request("tools/call", name=name, arguments={}))["result"]
        require(task["resultType"] == "task" and task["pollIntervalMs"] == 25)
        return task

    discovery = (await owner.request("server/discover"))["result"]
    require(wire.REVISION in discovery["supportedVersions"] and discovery["capabilities"]["extensions"][ID] == {})
    # Request without the extension on the very same endpoint and principal.
    sync = (await one(owner.remote, request(name="optional", arguments={})))["result"]
    require(sync["resultType"] == "complete" and sync["content"][0]["text"] == "sync")
    missing = (await one(owner.remote, request(name="review", arguments={})))["error"]
    require(missing["code"] == -32021 and missing["data"]["requiredCapabilities"]["extensions"][ID] == {})
    checks.append("per-request negotiation")

    ready = (await owner.poll(await create("optional")))["result"]
    require(ready["status"] == "completed" and ready["result"]["content"][0]["text"] == "ready")
    checks.append("deferred completion")

    task = await create("review")
    key = task["taskId"]
    waiting = (await owner.poll(task))["result"]
    require(waiting["status"] == "input_required" and set(waiting["inputRequests"]) == {"draft", "release"})
    # Only approve these exact synthetic prompts. A real host must consult the user.
    for field, item in waiting["inputRequests"].items():
        require(item["params"] == {"mode": "form", "message": f"Approve {field}?", "requestedSchema": {
            "type": "object", "properties": {"confirm": {"type": "boolean"}}, "required": ["confirm"]}})
    yes = {"action": "accept", "content": {"confirm": True}}
    unknown = await owner.request("tasks/get", taskId="unknown")
    require(unknown["error"]["code"] == -32602)
    for method in ("tasks/get", "tasks/update", "tasks/cancel"):
        params = {"inputResponses": {"release": yes}} if method == "tasks/update" else {}
        denied = await foreign.request(method, taskId=key, **params)
        require(denied["error"] == unknown["error"])
    checks.append("unknown and foreign handles")

    ack = await owner.request("tasks/update", taskId=key, inputResponses={"draft": yes})
    require(ack["result"]["resultType"] == "complete")
    # Resume in a fresh client with the same identity and the last known poll hint.
    resumed = TaskClient(owner.remote)
    partial = (await resumed.poll(waiting))["result"]
    require(partial["status"] == "input_required" and partial["inputRequests"] == {
        "release": waiting["inputRequests"]["release"]})
    ack = await resumed.request("tasks/update", taskId=key, inputResponses={
        "draft": {"action": "decline"}, "release": yes})
    require(ack["result"]["resultType"] == "complete")
    done = (await resumed.poll(partial))["result"]
    require(done["status"] == "completed" and done["result"]["content"][0]["text"] == "approved")
    checks.append("partial updates, resume and stale answer")

    business = (await owner.poll(await create("business")))["result"]
    require(business["status"] == "completed" and business["result"]["isError"] is True)
    checks.append("completed tool error")
    failed = (await owner.poll(await create("protocol")))["result"]
    require(failed["status"] == "failed" and failed["error"] == {"code": -32603, "message": "synthetic failure"})
    checks.append("failed protocol error")

    pending = await create("pending")
    try:
        await owner.poll(pending, max_polls=2)
    except TimeoutError:
        pass
    else:
        raise ValueError("Expected bounded polling to stop")
    key = pending["taskId"]
    await asyncio.sleep(pending["pollIntervalMs"] / 1000)
    require((await owner.request("tasks/get", taskId=key))["result"]["status"] == "working")
    checks.append("bounded polling leaves work running")
    for _ in range(2):
        ack = await owner.request("tasks/cancel", taskId=key)
        require(ack["result"]["resultType"] == "complete")
        require((await owner.poll(pending))["result"]["status"] == "cancelled")
    checks.append("cancellation, late completion and repeated cancel")
    return checks


def inputs():
    paths = [SERVER, Path(__file__), ROOT / "tools/compat/pins.json", ROOT / "tools/compat/tasks.py",
             ROOT / "tools/compat/store.py", ROOT / "tools/peer/package.json", ROOT / "tools/peer/package-lock.json",
             ROOT / "tools/remote/requirements.txt", *(ROOT / "tools/remote").glob("*.py")]
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def main():
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    snapshot = inputs()
    pins = json.loads((ROOT / "tools/compat/pins.json").read_bytes())
    require(pins["tasks"]["revision"] == wire.REVISION and pins["tasks"]["id"] == ID)
    checks, counters = asyncio.run(run())
    require(counters == {"version": pins["typescript"], "revision": wire.REVISION,
                         "created": 5, "answered": 1, "aborted": 1})
    require(len(checks) == len(set(checks)) == 8 and inputs() == snapshot)
    report = {"inputs": snapshot, "extension": pins["tasks"], "server": counters,
              "profile": "Python TaskClient to TypeScript McpServer over synthetic loopback HTTPS",
              "passed": checks}
    REPORT.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print("Tasks client passed 8 independent peer checks. See build/task-client-peer.json")


if __name__ == "__main__":
    main()
