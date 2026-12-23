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
from .remote.fixture import one, request
from .remote.server import serve
from .remote.workers import Pool, Worker, conformance_pool

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "tools/referee/node_modules/@modelcontextprotocol/conformance"
VERSION = "0.2.0"
REQUIREMENTS = "ae2f4f6210fd729e2e318edd5bbfa31a43cee0bc608e48052fa26dbf1d939b57"
REVISION = "2026-07-28"
REPORT = ROOT / "build/server-conformance.json"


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
                         and re.fullmatch(r"[\w.-]+", item["id"]))
            clean.append({"id": item["id"], "status": item["status"]})
        results[match[1]] = clean
    if set(expected) != results.keys():
        raise ValueError(f"Missing referee results for {sorted(set(expected) - results.keys())}")
    return results


def passed(checks):
    statuses = {check["status"] for check in checks}
    return "FAILURE" not in statuses and "SUCCESS" in statuses


async def run(binary, expected, *, isolated=False):
    pool = conformance_pool(binary)
    selection = (["--spec-version", REVISION, "--scenario", expected[0]] if isolated
                 else ["--requirements", REVISION])
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "results"
        async with serve(pool) as base:
            child = await asyncio.create_subprocess_exec(
                "node", str(PACKAGE / "dist/index.js"), "server", "--url", base + "/mcp",
                *selection, "-o", str(output), cwd=tmp, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            try:
                code = await asyncio.wait_for(child.wait(), 90 if isolated else 480)
            finally:
                if child.returncode is None:
                    child.kill()
                    await child.wait()
        wire.require(not pool.live and not pool.held and not pool.waiting)
        return {"exit": code, "pool": dict(pool.counts), "checks": read_checks(output, expected)}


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
    async with serve(profile) as base:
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
        first = request(name="test_input_required_result_elicitation", arguments={})
        first["params"]["_meta"]["io.modelcontextprotocol/clientCapabilities"] = {"elicitation": {}}
        challenge = (await one(remote, first))["result"]
        retry = request(ident=2, **first["params"], requestState=challenge["requestState"],
                        inputResponses={"user_name": {"action": "accept", "content": {"name": "Example"}}})
        wire.require((await one(remote, retry))["result"]["resultType"] == "complete")
        retry["id"] = 3
        wire.require((await one(remote, retry))["error"]["code"] == -32602)
    wire.require(not profile.live and not profile.counts["busy"])
    return dict(pool.counts)


def healthy(result, scored):
    return (result["exit"] == 0 and not result["pool"].get("busy")
            and all(passed(result["checks"][name]) for name in scored))


def checked_runtime(runtime):
    files = launch.checked_files(runtime.resolve())
    binary = files[launch.BINARY]
    inputs = json.loads(files["evidence/source.json"])
    paths = ("tools/conformance.py", "tools/launch.py", "tools/referee/package-lock.json",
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
    shared = data["shared"] = await run(binary, scored + other)
    separate = data["isolated"] = {}
    for name in scored:
        separate[name] = await run(binary, [name], isolated=True)
        print(name, "shared", passed(shared["checks"][name]), "isolated",
              passed(separate[name]["checks"][name]), flush=True)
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="trusted extracted Linux amd64 preview directory")
    asyncio.run(main(parser.parse_args().runtime))
