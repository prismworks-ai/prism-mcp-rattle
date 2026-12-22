"""Run the packaged synthetic stock server in a restricted Linux container."""
import argparse
import hashlib
import json
import os
import re
import select
import subprocess
import sys
from pathlib import Path

RUNTIME = "alpine@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f"
BINARY = "bin/prism-stock"
FIXTURE = "examples/stock.json"


def checked_files(root):
    """Check the unpacked payload. Authenticate the outer archive separately."""
    def read(name):
        path = root / name
        if (not re.fullmatch(r"[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*", name)
                or any(part in (".", "..") for part in name.split("/"))
                or path.resolve() != path or not path.is_file()):
            raise ValueError(f"Invalid payload path {name!r}")
        return path.read_bytes()

    manifest = json.loads(read("manifest.json"))
    if manifest["profile"] != "linux-amd64" or manifest["runtime"] != RUNTIME:
        raise ValueError("Wrong runtime profile")
    files = {}
    for name, expected in manifest["files"].items():
        data = read(name)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {name}")
        files[name] = data
    digest = hashlib.sha256(files[BINARY]).hexdigest()
    proof = json.loads(files["evidence/verification.json"])
    peer = json.loads(files["evidence/peer.json"])["result"]
    if (proof["executable_sha256"] != digest
            or any([s["mode"] for s in peer.get(direction, [])] != ["direct", "discovery-first"]
                   or any(s["executable_sha256"] != digest for s in peer[direction])
                   for direction in ("sessions", "reverse"))):
        raise ValueError("Executable differs from local evidence")
    return files


def command(binary, *, interactions=False):
    # One exact-length read leaves the following stdin bytes for MCP.
    script = (
        f"dd iflag=fullblock bs={len(binary)} count=1 of=/tmp/stock status=none\n"
        f"echo '{hashlib.sha256(binary).hexdigest()}  /tmp/stock' | sha256sum -c - >/dev/null\n"
        "chmod 500 /tmp/stock\nexec /tmp/stock --stdio" + ("-interactions" if interactions else "")
    )
    return ["docker", "run", "--rm", "-i", "--platform", "linux/amd64",
            "--network", "none", "--read-only", "--user", "1000:1000",
            "--cap-drop", "ALL", "--security-opt=no-new-privileges",
            "--pids-limit=32", "--cpus=2", "--memory=384m",
            "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=64m", RUNTIME, "sh", "-ec", script]


def demo(binary, fixture):
    # The hidden fixture needs a separate principal, unavailable in this launcher.
    rows = [row for row in json.loads(fixture) if row["policy"] == "allow"]
    if len(rows) != 6:
        raise ValueError("Incomplete tutorial")
    frames = b"".join(json.dumps(row["request"]).encode() + b"\n" for row in rows)
    run = subprocess.run(command(binary), input=binary + frames, stdout=subprocess.PIPE,
                         timeout=120, check=True)
    replies = run.stdout.split(b"\n")
    if len(replies) != len(rows) + 1 or replies[-1]:
        raise ValueError("Unexpected stdout framing")
    # Independent requests can complete out of order. Preserve ID types.
    expected = {json.dumps(row["expected"]["id"]): row["expected"] for row in rows}
    for line in replies[:-1]:
        reply = json.loads(line)
        want = expected.pop(json.dumps(reply["id"]))
        if json.dumps(reply, sort_keys=True) != json.dumps(want, sort_keys=True):
            raise ValueError("Unexpected tutorial response")
    print("Passed 6 stock exchanges including 7 available units for A17 and rejection of numeric SKU 17.")


def serve(binary, *, interactions=False):
    with subprocess.Popen(command(binary, interactions=interactions), stdin=subprocess.PIPE) as process:
        try:
            process.stdin.write(binary)
            process.stdin.flush()
            while process.poll() is None:
                if not select.select([sys.stdin], [], [], 0.25)[0]:
                    continue
                chunk = os.read(0, 4096)
                if not chunk:
                    break
                process.stdin.write(chunk)
                process.stdin.flush()
            process.stdin.close()
        except BrokenPipeError:
            pass
        return process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check payload hashes offline")
    mode.add_argument("--demo", action="store_true", help="run the six stock examples and exit")
    mode.add_argument("--interactions", action="store_true", help="serve the synthetic consent and subscription fixture")
    args = parser.parse_args()
    files = checked_files(Path(__file__).resolve().parent)
    if args.check:
        print("Payload hashes match both local build reports.")
    elif args.demo:
        demo(files[BINARY], files[FIXTURE])
    else:
        return serve(files[BINARY], interactions=args.interactions)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as error:
        sys.exit(f"Preview failed: {error}")
