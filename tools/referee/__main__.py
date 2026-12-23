"""Run all frozen 2026-07-28 client scenarios, one local referee at a time."""
import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from tools.conformance import PACKAGE, REVISION, ROOT, checked_runtime, read_checks, requirements
from tools.remote.wire import require
from .client import PROFILES
from .oauth import DENIALS

REPORT = ROOT / "build/client-conformance.json"


def evaluate(name, code, directory):
    checks = read_checks(directory, [name], client=True)[name]
    marker = next(directory.rglob("checks.json")).with_name("stdout.txt").read_bytes()
    outcome = "denied" if name in DENIALS else "completed"
    # Several negative scenarios allow any client error. Require our own
    # confirmation that the expected refusal actually occurred.
    observed = marker.strip() == ("prism-client " + outcome).encode()
    statuses = {c["status"] for c in checks}
    ok = code == 0 and observed and "SUCCESS" in statuses and not {"FAILURE", "WARNING"} & statuses
    return {"exit": code, "outcome": outcome if observed else "unexpected", "passed": ok, "checks": checks}


async def scenario(runtime, name):
    # The upstream launcher splits --command on spaces. Keep paths, test
    # credentials and scenario parameters out of its shell command.
    env = {k: v for k, v in os.environ.items() if not k.startswith("MCP_CONFORMANCE_")}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    env["PRISM_REFEREE_RUNTIME"] = str(runtime)
    env["PRISM_REFEREE_SCENARIO"] = name
    with tempfile.TemporaryDirectory() as tmp:
        proc = await asyncio.create_subprocess_exec(
            "node", str(PACKAGE / "dist/index.js"), "client", "--spec-version", REVISION,
            "--scenario", name, "--command", "python3 -m tools.referee.client", "-o", tmp,
            cwd=ROOT, env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            code = await asyncio.wait_for(proc.wait(), 60)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        return evaluate(name, code, Path(tmp))


async def main(runtime):
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    runtime = runtime.resolve()
    _, data = checked_runtime(runtime)
    scored, other = requirements("client")
    require(set(PROFILES) == {s for s in scored if not s.startswith("auth/")} and DENIALS.keys() <= set(scored))
    results = {}
    for name in scored:
        try:
            result = await scenario(runtime, name)
        except (ValueError, KeyError, TypeError, OSError, TimeoutError) as error:
            result = {"exit": None, "outcome": type(error).__name__, "passed": False, "checks": []}
        results[name] = result
        print("PASS" if result["passed"] else "FAIL", name, result["outcome"], flush=True)
    data.update(scored=scored, excluded=other, results=results)
    REPORT.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    passed = sum(value["passed"] for value in results.values())
    counts = Counter(c["status"] for r in results.values() for c in r["checks"])
    print(f"Client {passed}/{len(scored)} scored, checks {dict(counts)}")
    print("Details in build/client-conformance.json")
    if passed != len(scored):
        raise SystemExit("Client conformance failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path, help="trusted extracted Linux amd64 preview directory")
    asyncio.run(main(parser.parse_args().runtime))
