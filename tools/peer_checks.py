"""Compare both directions of the optional, pinned TypeScript stdio suite."""
from contextlib import contextmanager
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile

import verify

DIRECTORY = verify.ROOT / "tools/peer"
REPORT = verify.ROOT / "build/peer.json"
INPUTS = ("tools/peer_checks.py", "tools/peer/peer.mts", "tools/peer/server.mts", "tools/peer/tsconfig.json",
          "tools/peer/package.json", "tools/peer/package-lock.json")
CLIENT = "@modelcontextprotocol/client"
SERVER = "@modelcontextprotocol/server"
PRIMITIVES = ["resources/list", "resources/templates/list", "resources/read", "resources/read",
              "resources/read", "prompts/list", "prompts/get", "prompts/get", "completion/complete",
              "completion/complete", "completion/complete"]
HANDLED = ["read", "read", "prompt", "completion", "completion"]
MODES = ("direct", "discovery-first")
VERSION = "2.6.0"
REVISION = "2026-07-28"


def hashes(files):
    inputs = dict(files)
    for name in INPUTS:
        path = verify.ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular file at {name}")
        inputs[name] = path.read_bytes()
    return verify.hashes(inputs)


def expected(node, digest):
    # Build the expected call and entry order from the independent raw-frame cases.
    cases = [c for c in verify.server_cases.cases((verify.ROOT / verify.FIXTURES).read_bytes()) if c.target]
    sessions, reverse = [], []
    outcomes, local, calls = [], [], []
    for case in cases:
        reply = case.replies[0]
        if "error" in reply:
            outcomes.append(f"protocol {reply['error']['code']}")
        elif reply["result"].get("isError"):
            outcomes.append("tool-error")
            local.append("local-input " + case.target)
            continue
        else:
            outcomes.append(f"units {reply['result']['structuredContent']['units']}")
        calls.append(case.target)
    for mode in MODES:
        prefix = [] if mode == "direct" else ["server/discover", "tools/list", "tools/list"]
        sessions.append({
            "mode": mode, "primitives": PRIMITIVES.copy(), "handled": HANDLED.copy(),
            "sent": prefix + [c.target for c in cases], "outcomes": outcomes,
            "observed": [f"entry {index} {c.target}" for index, c in enumerate(cases, len(prefix) + 1) if c.entries],
            "executable_sha256": digest,
        })
        reverse.append({**sessions[-1], "primitives": PRIMITIVES.copy(), "handled": HANDLED.copy(), "sent": prefix + calls,
                        "outcomes": [item for item in outcomes if item != "tool-error"] + local})
    return {"client": CLIENT, "version": VERSION, "node": node, "revision": REVISION,
            "sessions": sessions, "server": SERVER, "reverse": reverse}


def matches(result, digest):
    return (isinstance(result, dict) and isinstance(result.get("node"), str)
            and re.fullmatch(r"v\d+\.\d+\.\d+", result["node"]) is not None
            and isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest) is not None
            and result == expected(result["node"], digest))


def current(files, digest):
    try:
        data = json.loads(REPORT.read_text(encoding="utf-8"))
        return (isinstance(data, dict) and data.get("inputs") == hashes(files)
                and matches(data.get("result"), digest))
    except (OSError, ValueError):
        return False


@contextmanager
def child(*args, **kwargs):
    process = subprocess.Popen(*args, **kwargs)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout):
            if pipe is not None:
                pipe.close()


def reverse_session(files, mode, node):
    """Join the SDK server's pipes directly to the isolated client after the source tar."""
    if mode not in MODES:
        raise ValueError("Unexpected client mode")
    archive = verify.archive(files)
    flag = "--client-peer-" + mode
    build = verify.COMPILE.replace("tar -xf -", f"head -c {len(archive)} | tar -xf -")
    script = ("set -o pipefail\n{\n" + verify.CHECK + build +
              "} >&2\nexec timeout -k 2s 60s /tmp/example " + flag)
    with TemporaryFile() as client_log, TemporaryFile() as server_log:
        with child(verify.docker_command(script, True), stdin=subprocess.PIPE,
                   stdout=subprocess.PIPE, stderr=client_log) as client:
            client.stdin.write(archive)
            client.stdin.flush()
            with child(["node", "dist/server.mjs"], cwd=DIRECTORY, stdin=client.stdout,
                       stdout=client.stdin, stderr=server_log) as server:
                # Parent copies must close so that EOF propagates in both directions.
                client.stdin.close()
                client.stdout.close()
                status = client.wait(timeout=300)
                other = server.wait(timeout=10)
                if status or other:
                    raise ValueError(f"Reverse {mode} failed (client {status}, server {other})")
        client_log.seek(0)
        lines = client_log.read().decode().splitlines()
        server_log.seek(0)
        trace = json.load(server_log)
    if any(trace.pop(k) != v for k, v in (("server", SERVER), ("version", VERSION),
                                          ("node", node), ("revision", REVISION))):
        raise ValueError("Unexpected server, runtime or revision")
    if set(trace) != {"sent", "observed", "primitives", "handled"} or not lines or lines[-1] != flag + " ok":
        raise ValueError(f"Incomplete reverse {mode} session")
    builds = [(i, line[:64]) for i, line in enumerate(lines)
              if re.fullmatch(r"[a-f0-9]{64}  /tmp/example", line)]
    if len(builds) != 1:
        raise ValueError("Missing or ambiguous Rattle executable")
    first, digest = builds[0]
    return {**trace, "outcomes": lines[first + 1:-1], "mode": mode, "executable_sha256": digest}


def compare(data):
    """The only permitted difference is local versus remote rejection of numeric SKUs."""
    for left, right in zip(data["sessions"], data["reverse"], strict=True):
        mode = left["mode"]
        for key in ("mode", "executable_sha256", "observed", "primitives", "handled"):
            if left[key] != right[key]:
                raise ValueError(f"{mode}: peers disagree on {key}")
        if left["sent"][:-2] != right["sent"] or left["outcomes"][:-2] != right["outcomes"][:-2]:
            raise ValueError(f"{mode}: different request sequence or outcomes")
        if (left["outcomes"][-2:] != ["tool-error", "tool-error"]
                or right["outcomes"][-2:] != ["local-input " + tool for tool in left["sent"][-2:]]):
            raise ValueError(f"{mode}: unexpected invalid-input behavior")


def run():
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    files = verify.snapshot()
    before = hashes(files)
    subprocess.run(["node", "node_modules/typescript/bin/tsc"], cwd=DIRECTORY, check=True, timeout=90)
    result = subprocess.run(["node", "dist/peer.mjs"], cwd=DIRECTORY, check=True,
                            stdout=subprocess.PIPE, text=True, timeout=600)
    data = json.loads(result.stdout)
    digest = data["sessions"][0]["executable_sha256"]
    data["server"] = SERVER
    data["reverse"] = []
    for mode in MODES:
        session = reverse_session(files, mode, data["node"])
        data["reverse"].append(session)
        print(f"Rattle client {mode}: {len(session['observed'])} handler entries, clean exit", flush=True)
    compare(data)
    if not matches(data, digest):
        raise ValueError("Unexpected SDK, method order, executable or handler observations")
    if before != hashes(verify.snapshot()):
        raise ValueError("Inputs changed during peer testing")
    with NamedTemporaryFile("w", dir=REPORT.parent, encoding="utf-8", delete=False) as temp:
        json.dump({"inputs": before, "result": data}, temp, indent=2)
        temp.write("\n")
    Path(temp.name).replace(REPORT)
    print(f"TypeScript client and server {VERSION} passed both stdio modes for {REVISION}. Wrote build/peer.json.")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
