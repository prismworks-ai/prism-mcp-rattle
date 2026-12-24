"""Run the pinned MCP server referee against the packaged Linux worker on loopback."""
import argparse
import asyncio
import hashlib
import json
import re
import tempfile
from collections import Counter
from pathlib import Path

from tools import launch
from .remote import wire
from .remote.client import Remote
from .remote.fixture import conformance_host, one, request
from .remote.server import serve
from .remote.workers import Pool, Worker, conformance_pool

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "tools/referee/node_modules/@modelcontextprotocol/conformance"
VERSION = "0.2.0"
REQUIREMENTS = "ae2f4f6210fd729e2e318edd5bbfa31a43cee0bc608e48052fa26dbf1d939b57"
REVISION = "2026-07-28"
REPORT = ROOT / "build/server-conformance.json"


# Separate local regression checks. Never add these to the pinned score.
SCHEMA_PROBE = "json-schema-2020-12"
HEADER_PROBE = "http-custom-header-server-validation"
PROBES = {
    SCHEMA_PROBE: Counter(["json-schema-2020-12-tool-found", "json-schema-2020-12-$schema",
                           "json-schema-2020-12-$defs", "json-schema-2020-12-additionalProperties",
                           "sep-2106-composition-keywords-preserved", "sep-2106-conditional-keywords-preserved",
                           "sep-2106-anchor-keyword-preserved", "wire-schema-valid"]),
    HEADER_PROBE: Counter({"sep-2243-server-decode-base64": 1, "sep-2243-server-reject-invalid-param-chars": 2,
                           "sep-2243-server-validate-param-match": 3, "sep-2243-server-reject-param-mismatch": 3,
                           "wire-schema-valid": 1}),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def requirements(role="server"):
    meta = json.loads((PACKAGE / "package.json").read_bytes())
    raw = (PACKAGE / f"requirements/{REVISION}.yaml").read_bytes()
    if meta["version"] != VERSION or digest(raw) != REQUIREMENTS or wire.REVISION != REVISION:
        raise ValueError("Unexpected referee or frozen requirements")
    # Only parse this exact, digest-checked document.
    spec = raw.decode()
    if role == "client":
        scored = re.findall(r"^  - ([\w/-]+)$", spec.split("\nclient:\n")[1].split("\nnot_scored:")[0], re.M)
        other = re.findall(r"^  - scenario: ([\w/-]+)\n    leg: client$", spec, re.M)
        wire.require(len(scored) == 32 and len(other) == 7 and len(set(scored + other)) == 39)
        return scored, other
    wire.require(role == "server")
    scored = re.findall(r"^  - ([\w-]+)$", spec.split("\nserver:\n")[1].split("\nclient:")[0], re.M)
    other = re.findall(r"^  - scenario: ([\w-]+)\n    leg: server$", spec, re.M)
    wire.require(len(scored) == 37 and len(other) == 13 and len(set(scored + other)) == 50)
    wire.require(set(PROBES) <= set(other))
    return scored, other


def read_checks(directory, expected, *, client=False):
    results = {}
    prefix = "" if client else "server-"
    for file in directory.rglob("checks.json"):
        path = file.parent.relative_to(directory).as_posix()
        match = re.fullmatch(prefix + r"(.+)-\d{4}-\d\d-\d\dT[\d-]+Z", path)
        if not match or match[1] not in expected or match[1] in results:
            raise ValueError("Unknown or duplicate scenario")
        checks = json.loads(file.read_bytes())
        wire.require(isinstance(checks, list) and checks)
        clean = []
        for item in checks:
            wire.require(item["status"] in {"SUCCESS", "FAILURE", "WARNING", "SKIPPED", "INFO"}
                         and (re.fullmatch(r"[\w.-]+", item["id"])
                              or (not client and match[1] == SCHEMA_PROBE and item["id"] in PROBES[SCHEMA_PROBE])))
            clean.append({"id": item["id"], "status": item["status"]})
        results[match[1]] = clean
    if set(expected) != results.keys():
        raise ValueError(f"Missing referee results for {sorted(set(expected) - results.keys())}")
    return results


def passed(checks):
    statuses = {check["status"] for check in checks}
    return "FAILURE" not in statuses and "SUCCESS" in statuses


async def referee(url, expected, *, isolated=False, extension=False):
    selection = (["--spec-version", REVISION, "--scenario", expected[0]] if isolated
                 else ["--requirements", REVISION])
    if extension:
        # Extension scenarios are outside the CLI's dated core timeline.
        wire.require(isolated and len(expected) == 1)
        selection = ["--scenario", expected[0]]
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "results"
        child = await asyncio.create_subprocess_exec(
            "node", str(PACKAGE / "dist/index.js"), "server", "--url", url,
            *selection, "-o", str(output), cwd=tmp, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            code = await asyncio.wait_for(child.wait(), 90 if isolated else 480)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        return {"exit": code, "checks": read_checks(output, expected)}


async def run(binary, expected, *, isolated=False):
    pool = conformance_pool(binary)
    async with conformance_host(pool) as base:
        result = await referee(base + "/mcp", expected, isolated=isolated)
    wire.require(not pool.live and not pool.held and not pool.waiting)
    return {**result, "pool": dict(pool.counts)}


async def controls(binary):
    # Exercise pressure on the original paginated profile with no extra slots.
    pool = Pool(lambda counts: Worker.example(binary, "--stdio-peer", counts))
    async with serve(pool) as base:
        remote = Remote(base)
        cursors = []
        for i in range(4):
            reply = await one(remote, request("tools/list", i))
            cursors.append(reply["result"]["nextCursor"])
        wire.require(len(pool.held) == 4)
        wire.require("result" in await one(remote, request("server/discover", 5)))
        stale = await one(remote, request("tools/list", 6, cursor=cursors[0]))
        wire.require(stale["error"]["code"] == -32602)
        page = await one(remote, request("tools/list", 7, cursor=cursors[1]))
        wire.require(len(page["result"]["tools"]) == 1)
    wire.require(not pool.live and pool.counts["reclaimed_cursors"] == 1 and not pool.counts["busy"])

    profile = conformance_pool(binary)
    async with conformance_host(profile) as base:
        remote = Remote(base)
        denied = await one(remote, request("prompts/get", name="test_prompt_with_embedded_resource",
                                           arguments={"resourceUri": "file:///unavailable"}))
        wire.require(denied["error"]["code"] == -32602)
        bad = await one(remote, request(name="test_simple_text", arguments={"unexpected": True}))
        wire.require(bad["result"]["isError"] is True)
        log = request(name="test_logging_tool", arguments={})
        log["params"]["_meta"]["io.modelcontextprotocol/logLevel"] = "info"
        frames = [wire.decode(row) async for row in remote.exchange(wire.encode(log))]
        wire.require(len(frames) == 2 and frames[0]["method"] == "notifications/message"
                     and frames[1]["result"]["resultType"] == "complete")
    wire.require(not profile.live and not profile.counts["busy"])
    return dict(pool.counts)


async def retry_controls(binary):
    """Count actual handler entries independently of the result discriminator."""
    capabilities = {"elicitation": {}, "sampling": {}, "roots": {}}
    name = "test_input_required_result_elicitation"
    answer = {"action": "accept", "content": {"name": "Example"}}
    accepted = {"user_name": answer, "extra": {"action": "accept", "content": {}}}
    wrong = {"wrong_key": answer}

    def call(ident, tool=name, **fields):
        message = request(ident=ident, name=tool, arguments={}, **fields)
        message["params"]["_meta"]["io.modelcontextprotocol/clientCapabilities"] = capabilities
        return message

    def challenge(reply, keys=("user_name",)):
        result = reply["result"]
        wire.require(result["resultType"] == "input_required" and set(result["inputRequests"]) == set(keys))
        state = result["requestState"]
        wire.require(isinstance(state, str) and state)
        return state

    async def deny(remote, message):
        wire.require((await one(remote, message))["error"]["code"] == -32602)

    multi = "test_input_required_result_multiple_inputs"
    rejected = conformance_pool(binary)
    async with conformance_host(rejected) as base:
        remote = Remote(base)
        # Both referee probes start with unsolicited input. Neither can enter.
        orphan = challenge(await one(remote, call(1, inputResponses=accepted)))
        other = challenge(await one(remote, call(2, inputResponses=wrong)))
        wire.require(orphan != other)
        await deny(remote, call(3, "test_simple_text", inputResponses=accepted))
        await deny(remote, call(4, requestState=orphan + "x", inputResponses=accepted))
        await deny(remote, call(5, requestState=orphan, inputResponses={"user_name": 1}))
        await deny(remote, call(6, requestState=orphan, inputResponses=accepted))
        await deny(remote, call(7, "test_simple_text", requestState=other, inputResponses=accepted))
        await deny(remote, call(8, requestState=other, inputResponses=accepted))

        # A missing answer cannot mask an explicit refusal in the same batch.
        state = challenge(await one(remote, call(9, multi)), ("user_name", "message", "folders"))
        await deny(remote, call(10, multi, requestState=state, inputResponses={"user_name": {"action": "decline"}}))

        # Five challenges maximum, even when the gate never advances.
        state = challenge(await one(remote, call(11)))
        for ident in range(12, 16):
            fresh = challenge(await one(remote, call(ident, requestState=state)))
            wire.require(fresh != state)
            state = fresh
        await deny(remote, call(16, requestState=state, inputResponses=wrong))
    wire.require(not rejected.live and not rejected.counts["busy"] and not rejected.counts["entered"])

    redeemed = conformance_pool(binary)
    async with conformance_host(redeemed) as base:
        remote = Remote(base)
        first = challenge(await one(remote, call(1)))
        second = challenge(await one(remote, call(2, requestState=first, inputResponses=wrong)))
        wire.require(first != second)
        await deny(remote, call(3, requestState=first, inputResponses=accepted))
        complete = await one(remote, call(4, requestState=second, inputResponses=accepted))
        wire.require(complete["result"]["resultType"] == "complete" and not complete["result"].get("isError"))
        await deny(remote, call(5, requestState=second, inputResponses=accepted))
    wire.require(not redeemed.live and not redeemed.counts["busy"] and redeemed.counts["entered"] == 1)

    batches = conformance_pool(binary)
    async with conformance_host(batches) as base:
        remote = Remote(base)
        keys = ("user_name", "message", "folders")
        first = challenge(await one(remote, call(1, multi)), keys)
        partial = call(2, multi, requestState=first, inputResponses={"user_name": answer})
        second = challenge(await one(remote, partial), keys)
        wire.require(first != second)
        full = {"user_name": answer, "folders": {"roots": []},
                "message": {"role": "assistant", "model": "synthetic", "content": {"type": "text", "text": "Hi"}}}
        reply = await one(remote, call(3, multi, requestState=second, inputResponses=full))
        wire.require(reply["result"]["resultType"] == "complete" and not reply["result"].get("isError"))

        # Missing input in round two must not restart round one or skip to completion.
        tool = "test_input_required_result_multi_round"
        first = challenge(await one(remote, call(4, tool)))
        answered = call(5, tool, requestState=first, inputResponses={"user_name": answer})
        second = challenge(await one(remote, answered), ("colour",))
        missing = call(6, tool, requestState=second, inputResponses=wrong)
        third = challenge(await one(remote, missing), ("colour",))
        wire.require(len({first, second, third}) == 3)
        colour = {"colour": {"action": "accept", "content": {"color": "red"}}}
        await deny(remote, call(7, tool, requestState=second, inputResponses=colour))

        # Either request can win. The loser must see a stale handle.
        replies = await asyncio.gather(*(one(Remote(base), call(i, tool, requestState=third, inputResponses=colour))
                                         for i in (8, 9)))
        wire.require(sum(r.get("result", {}).get("resultType") == "complete"
                         and not r["result"].get("isError") for r in replies) == 1)
        wire.require(sum(r.get("error", {}).get("code") == -32602 for r in replies) == 1)
    wire.require(not batches.live and not batches.counts["busy"] and batches.counts["entered"] == 2)
    return {"rejected_entries": rejected.counts["entered"], "redeemed_entries": redeemed.counts["entered"],
            "batch_and_race_entries": batches.counts["entered"]}


async def contract_controls(binary):
    """Go beyond discovery. Exercise both branches and the nested local reference."""
    name = "json_schema_2020_12_tool"
    email = {"email": "test@example.invalid"}
    phone = {"contactMethod": "phone", "phone": "123", "address": {"city": "Example"}}
    invalid = [{}, {"phone": "123"}, {**email, "contactMethod": "phone"},
               {**phone, "address": {"city": 1}}, {**email, "unexpected": True}]
    rejected = conformance_pool(binary)
    async with conformance_host(rejected) as base:
        remote = Remote(base)
        for ident, args in enumerate(invalid, 1):
            reply = await one(remote, request(ident=ident, name=name, arguments=args))
            wire.require(reply["result"].get("isError") is True)
    wire.require(not rejected.live and not rejected.counts["busy"] and not rejected.counts["entered"])

    admitted = conformance_pool(binary)
    async with conformance_host(admitted) as base:
        remote = Remote(base)
        await one(remote, request("tools/list"))
        for ident, args in enumerate((email, phone), 2):
            reply = await one(remote, request(ident=ident, name=name, arguments=args))
            wire.require(reply["result"]["resultType"] == "complete" and not reply["result"].get("isError"))
        # The client learned the header from the listing. Exercise UTF-8 on the wire.
        msg = request(ident=4, name="test_custom_headers", arguments={"region": "Québec"})
        wire.require("mcp-param-region" in remote.plans[msg["params"]["name"]])
        reply = await one(remote, msg)
        wire.require(reply["result"]["resultType"] == "complete" and not reply["result"].get("isError"))
    wire.require(not admitted.live and not admitted.counts["busy"] and admitted.counts["entered"] == 3)
    return {"invalid_calls": len(invalid), "rejected_entries": rejected.counts["entered"],
            "admitted_entries": admitted.counts["entered"]}


def probe_passed(result, name):
    checks = result["checks"][name]
    # Header cases reuse IDs. A set comparison would hide missing cases.
    return (Counter(c["id"] for c in checks) == PROBES[name]
            and all(c["status"] == "SUCCESS" for c in checks))


def healthy(result, scored):
    return (result["exit"] == 0 and not result["pool"].get("busy")
            and all(passed(result["checks"][name]) for name in scored))


def checked_runtime(runtime, *, extra=()):
    files = launch.checked_files(runtime.resolve())
    binary = files[launch.BINARY]
    inputs = json.loads(files["evidence/source.json"])
    paths = (*extra, "tools/conformance.py", "tools/launch.py", "tools/referee/package-lock.json",
             "tools/referee/package.json", "tools/remote/requirements.txt",
             *(p.relative_to(ROOT).as_posix() for p in (ROOT / "tools/referee").glob("*.py")),
             *(p.relative_to(ROOT).as_posix() for p in (ROOT / "tools/remote").glob("*.py")))
    if any(inputs.get(p) != digest((ROOT / p).read_bytes()) for p in paths):
        raise ValueError("Use the matching source and runtime for this conformance run")
    return binary, {"revision": REVISION, "referee": VERSION, "requirements_sha256": REQUIREMENTS,
                    "lock_sha256": inputs["tools/referee/package-lock.json"],
                    "source_sha256": digest(files["evidence/source.json"]),
                    "executable_sha256": digest(binary)}


async def main(runtime):
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    binary, data = checked_runtime(runtime)
    scored, other = requirements()
    data.update(scored=scored, not_scored=other, cursor_control=await controls(binary))
    data["retry_control"] = await retry_controls(binary)
    data["contract_control"] = await contract_controls(binary)
    shared = data["shared"] = await run(binary, scored + other)
    separate = data["isolated"] = {}
    for name in scored:
        separate[name] = await run(binary, [name], isolated=True)
        print(name, "shared", passed(shared["checks"][name]), "isolated",
              passed(separate[name]["checks"][name]), flush=True)
    probes = data["unscored_isolated"] = {}
    for name in PROBES:
        probes[name] = await run(binary, [name], isolated=True)
        print("Unscored", name, "shared", probe_passed(shared, name), "isolated",
              probe_passed(probes[name], name), flush=True)
    REPORT.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    for mode in ("shared", "isolated"):
        def rows(name):
            return (shared if mode == "shared" else separate[name])["checks"][name]
        total = sum(passed(rows(name)) for name in scored)
        status = Counter(c["status"] for name in scored for c in rows(name))
        print(f"{mode} {total}/{len(scored)} scored, checks {dict(status)}")
    print("Shared host", shared["pool"])
    print("Isolated busy responses", sum(x["pool"].get("busy", 0) for x in separate.values()))
    print("Unscored scenarios with failures", [n for n in other if any(
        c["status"] == "FAILURE" for c in shared["checks"][n])])
    print("Details in build/server-conformance.json")
    if not healthy(shared, scored) or not all(healthy(separate[n], [n]) for n in scored):
        raise SystemExit("Server conformance check failed or encountered worker saturation")
    for name, result in probes.items():
        if not (healthy(result, [name]) and probe_passed(shared, name) and probe_passed(result, name)):
            raise SystemExit(f"Unscored server regression in {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="trusted extracted Linux amd64 preview directory")
    asyncio.run(main(parser.parse_args().runtime))
