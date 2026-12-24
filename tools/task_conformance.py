"""Run unscored Tasks scenarios in isolation against a protected synthetic host."""
import argparse
import asyncio
import json
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from aiohttp import web

from . import conformance as core
from .compat.store import Conflict, Missing, Store
from .compat.tasks import CAPS, ID, PROFILE, Draining, TaskClient, Tasks, capability, fault, missing
from .remote import wire
from .remote.auth import Login, body, session
from .remote.client import Remote
from .remote.fixture import CLIENT, SUBJECT, conformance_host, issuer, one, request
from .remote.server import serve
from .remote.workers import Pool, Worker, conformance_pool

REPORT = core.ROOT / "build/task-conformance.json"
MODE = "--stdio-task-peer"
JOBS = {"slow_compute", "failing_job", "protocol_error_job", "confirm_delete", "multi_input", "greet"}
SKIP = "tasks-status-notifications"
# Reviewed IDs in the pinned extension suite. Every scenario also performs wire validation.
EXPECTED = {
    "tasks-capability-negotiation": {
        "tasks-extension-advertised",
        "sep-2663-tasks-methods-non-declaring",
        "sep-2663-server-rejects-undeclared-client",
        "tasks-per-request-meta-opt-in",
    },
    "tasks-dispatch-and-envelope": {
        "sep-2663-tasks-result-removed-method-not-found",
        "tasks-removed-tasks-list",
        "tasks-server-directed-creation-no-hint",
        "sep-2663-legacy-task-param-ignored",
        "tasks-immediate-result-shortcut",
        "tasks-result-type-complete-on-non-task-responses",
        "sep-2663-durable-create-strong-consistency",
        "sep-2663-tasks-get-invalid-task-id-32602",
    },
    "tasks-lifecycle": {
        "tasks-sync-tool-call",
        "sep-2663-result-type-task-on-create",
        "sep-2663-tasks-get-status-working",
        "sep-2663-tasks-get-status-completed",
        "sep-2663-tool-error-uses-completed-status",
        "sep-2663-tasks-get-status-failed",
        "sep-2663-cancel-ack-empty-result",
        "tasks-cancel-terminal-idempotent-ack",
    },
    "tasks-mrtr-composition": {
        "sep-2663-mrtr-synchronous-before-task-creation",
    },
    "tasks-mrtr-input": {
        "sep-2663-tasks-get-status-input-required",
        "tasks-mrtr-tasks-update-resumes",
        "tasks-mrtr-partial-fulfillment",
    },
    "tasks-request-headers": {
        "tasks-headers-tolerate-mcp-method-on-tools-call",
        "sep-2663-routing-headers-accepted-on-tasks-get",
        "tasks-headers-reject-mismatched-method",
        "sep-2663-server-rejects-mismatched-mcp-name-on-tasks-get",
    },
    "tasks-request-state-removal": {
        "tasks-create-result-no-request-state",
        "tasks-get-detailed-no-request-state",
    },
    "tasks-required-task-error": {
        "sep-2663-server-returns-missing-capability-when-required",
        "sep-2663-server-returns-missing-capability-data-shape",
    },
    "tasks-wire-fields": {
        "tasks-wire-field-renames",
        "tasks-no-early-ttl-expiry",
        "tasks-no-related-task-meta-on-inlined-result",
    },
}


def passed(name, result):
    checks = result["checks"][name]
    expected = EXPECTED[name] | {"wire-schema-valid"}
    return (core.healthy(result, [name]) and len(checks) == len(expected)
            and {c["id"] for c in checks if c["status"] == "SUCCESS"} == expected)


def allow(owner, action, name, args):
    if owner != SUBJECT:
        return False
    if action.startswith("tasks/"):
        return True
    if name == "slow_compute":
        return (set(args) == {"seconds", "label"} and type(args["seconds"]) is int
                and 0 <= args["seconds"] <= 60 and isinstance(args["label"], str))
    if name in ("greet", "confirm_delete"):
        field = "name" if name == "greet" else "filename"
        return set(args) == {field} and isinstance(args[field], str) and 0 < len(args[field]) <= 256
    return name in JOBS and not args


class Fixture(Tasks):
    """Single synthetic user. Collect a name before queueing a private greeting."""

    def __init__(self, store, binary):
        super().__init__(store, SUBJECT, JOBS, allow, required=JOBS - {"slow_compute", "greet"},
                         confirmations={"confirm_delete": 1, "multi_input": 2}, ttl_ms=90000)
        self.binary = binary
        self.challenges = {}
        self.jobs = {}

    def prepare(self, msg):
        params, key = msg["params"], msg["id"]
        wire.require(set(params) <= {"name", "_meta", "arguments", "requestState", "inputResponses"}
                     and params.get("arguments", {}) == {})
        if not capability(params):
            return missing(key)
        caps = params["_meta"][CAPS]
        mode = caps.get("elicitation")
        if mode is None or (mode and "form" not in mode):
            return fault(key, -32021, "Missing form capability.", {"requiredCapabilities": {"elicitation": {"form": {}}}})
        now = time.monotonic()
        self.challenges = {k: v for k, v in self.challenges.items() if v[0] > now}
        binding = (self.owner, caps, params["_meta"].get("io.modelcontextprotocol/clientInfo"))
        if "inputResponses" not in params:
            wire.require("requestState" not in params and len(self.challenges) < 8)
            state = secrets.token_urlsafe(32)
            self.challenges[state] = (now + 30, binding)
            schema = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
            question = {"method": "elicitation/create", "params": {
                "message": "Who should be greeted?", "mode": "form", "requestedSchema": schema}}
            return {"jsonrpc": "2.0", "id": key, "result": {"resultType": "input_required",
                    "requestState": state, "inputRequests": {"user_name": question}}}
        state, answers = params["requestState"], params["inputResponses"]
        wire.require(self.challenges[state][1] == binding and isinstance(answers, dict) and set(answers) == {"user_name"})
        answer = answers["user_name"]
        wire.require(isinstance(answer, dict) and set(answer) == {"action", "content"}
                     and answer["action"] == "accept" and isinstance(answer["content"], dict)
                     and allow(self.owner, "create", "greet", answer["content"]))
        del self.challenges[state]
        return {**msg, "params": {"name": "greet", "arguments": answer["content"], "_meta": params["_meta"]}}

    async def dispatch(self, msg, expiry):
        params = msg.get("params", {})
        if msg.get("method") == "tools/call" and isinstance(params, dict):
            if params.get("name") == "greet":
                return None  # Public greetings always run synchronously.
            if params.get("name") == "test_tool_with_task":
                try:
                    msg = self.prepare(msg)
                except (KeyError, TypeError, ValueError):
                    return fault(msg.get("id"), -32602, "Invalid challenge.")
                if "method" not in msg:
                    return msg
        reply = await super().dispatch(msg, expiry)
        result = (reply or {}).get("result", {})
        if result.get("resultType") == "task":
            delay = params.get("arguments", {}).get("seconds", 0)
            if params["name"] == "failing_job":
                delay = 1
            self.schedule(result["taskId"], 0, delay)
        elif "result" in (reply or {}) and msg["method"] == "tasks/update":
            key = params["taskId"]
            for current, stage, generation in await asyncio.to_thread(self.store.pending, self.owner):
                if current == key and stage == "queued":
                    self.schedule(key, generation, 0)
        return reply

    def schedule(self, key, generation, delay):
        async def execute():
            await asyncio.sleep(delay)
            try:
                # Wait before claiming the original generation. A cancellation or
                # expiry while queued is still checked by the store.
                await self.wait_for_capacity()
                await self.run(key, lambda: Worker.example(self.binary, MODE), generation=generation)
            except (Conflict, Missing, Draining):
                pass  # Cancellation, expiry or shutdown before the claim.

        # A duplicate update must never advance a delayed job or start it twice.
        if (key, generation) not in self.jobs:
            self.jobs[key, generation] = asyncio.create_task(execute())

    async def close(self):
        jobs = self.jobs.values()
        for job in jobs:
            if not job.done():
                job.cancel()
        results = await asyncio.gather(*jobs, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result


@asynccontextmanager
async def relay(mock, token):
    """The CLI has no login hook. Supply only synthetic auth to a fixed TLS origin."""
    path = "/" + secrets.token_urlsafe(32)

    async def forward(req):
        if (req.raw_path != path or req.headers.getall("Host", []) != [host]
                or "Origin" in req.headers or "Authorization" in req.headers or "Content-Encoding" in req.headers):
            return web.Response(status=403)
        headers = [(k, v) for k, v in req.headers.items()
                   if k.lower() in ("accept", "content-type") or k.lower().startswith("mcp-")]
        headers.append(("Authorization", "Bearer " + token))
        async with asyncio.timeout(30):
            raw = await req.read()
            async with http.post(mock.resource, data=raw, headers=headers,
                                 ssl=mock.trust, allow_redirects=False) as response:
                # Empty denials can omit a media type. Preserve the upstream
                # status without forwarding its authentication challenge.
                reply = {"Cache-Control": "no-store"}
                if "Content-Type" in response.headers:
                    reply["Content-Type"] = response.headers["Content-Type"]
                return web.Response(body=await body(response, wire.LIMIT), status=response.status, headers=reply)

    app = web.Application(client_max_size=wire.LIMIT + 1)
    app.router.add_post(path, forward)
    runner = web.AppRunner(app, access_log=None, auto_decompress=False)
    async with session() as http:
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            host = "127.0.0.1:" + str(runner.addresses[0][1])
            yield "http://" + host + path
        finally:
            await runner.cleanup()


async def default_control(binary):
    """Offering the extension to the core profile cannot enable Tasks."""
    pool = conformance_pool(binary)
    async with conformance_host(pool) as base:
        remote = Remote(base)
        for msg in (request("server/discover"), request("tasks/get", 2, taskId="unknown")):
            msg["params"]["_meta"][CAPS] = {"extensions": PROFILE}
            reply = await one(remote, msg)
            if msg["method"] == "server/discover":
                wire.require(ID not in reply["result"]["capabilities"].get("extensions", {}))
            else:
                wire.require(reply["error"]["code"] == -32601)
    wire.require(not pool.live and not pool.counts["entered"] and not pool.counts["busy"])
    return {"advertised": False, "get_error": -32601, "handler_entries": 0}


@asynccontextmanager
async def protected(binary):
    with tempfile.TemporaryDirectory() as work:
        tasks = Fixture(Store(Path(work).resolve() / "jobs.db"), binary)
        pool = Pool(lambda counts: Worker.example(binary, MODE, counts))
        try:
            async with issuer() as mock, serve(pool, tls=mock.tls, policy=mock.policy, tasks=tasks) as base:
                mock.resource = base + "/mcp"
                auth = Login(base, mock.base, mock.trust, CLIENT, mock.callback)
                token = await auth.finish(await mock.consent(auth))
                yield base, mock, token, pool
        finally:
            await tasks.close()
        wire.require(not pool.live and not pool.held and not pool.waiting)

async def catalog_control(binary):
    """Check that the deferred greeting fulfills the original tool's output schema."""
    async with protected(binary) as (base, mock, token, pool):
        client = TaskClient(Remote(base, tls=mock.trust, token=token))
        listing = (await client.request("tools/list"))["result"]
        tools = {item["name"]: item for item in listing["tools"]}
        tool = "test_tool_with_task"
        wire.require(set(tools) == JOBS | {tool} and "nextCursor" not in listing)
        schema = tools[tool]["outputSchema"]
        wire.require(schema == tools["greet"]["outputSchema"] == {
            "type": "object", "properties": {"name": {"type": "string"}},
            "required": ["name"], "additionalProperties": False})
        call = {"name": tool, "arguments": {}}
        challenge = (await client.request("tools/call", **call))["result"]
        field, = challenge["inputRequests"]
        person = {"name": "Jo"}
        retry = dict(call, requestState=challenge["requestState"],
                     inputResponses={field: {"action": "accept", "content": person}})
        task = (await client.request("tools/call", **retry))["result"]
        replay = await client.request("tools/call", **retry)
        wire.require(replay["error"]["code"] == -32602)
        async with asyncio.timeout(15):
            while task["status"] == "working":
                await asyncio.sleep(task["pollIntervalMs"] / 1000)
                task = (await client.request("tasks/get", taskId=task["taskId"]))["result"]
        wire.require(task["status"] == "completed" and task["result"]["structuredContent"] == person)
        wire.require(not pool.counts["busy"])
        return {"listed_tools": len(tools), "structured_output": True, "replay_error": -32602}


async def run(binary, name):
    async with protected(binary) as (_, mock, token, pool):
        async with relay(mock, token) as url:
            result = await core.referee(url, [name], isolated=True, extension=True)
    return {**result, "pool": dict(pool.counts)}


async def main(runtime):
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    _, other = core.requirements()
    names = [name for name in other if name.startswith("tasks-") and name != SKIP]
    wire.require(set(names) == EXPECTED.keys() and SKIP in other)
    paths = ("tools/task_conformance.py", "tools/compat/pins.json",
             *(p.relative_to(core.ROOT).as_posix() for p in (core.ROOT / "tools/compat").glob("*.py")))
    binary, data = core.checked_runtime(runtime, extra=paths)
    pin = json.loads((core.ROOT / "tools/compat/pins.json").read_bytes())["tasks"]
    wire.require(pin["id"] == ID and pin["revision"] == core.REVISION)
    data["default_control"] = await default_control(binary)
    data["catalog_control"] = await catalog_control(binary)
    isolated = {}
    data.update(extension=pin, isolated=isolated, excluded={SKIP: "Polling only. Referee placeholder."})
    for name in names:
        isolated[name] = await run(binary, name)
        print(name, passed(name, isolated[name]), flush=True)
    REPORT.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    if not all(passed(name, isolated[name]) for name in names):
        raise SystemExit("Optional Tasks conformance failed")
    print("9/9 optional Tasks scenarios. See build/task-conformance.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="trusted extracted Linux amd64 preview directory")
    asyncio.run(main(parser.parse_args().runtime))
