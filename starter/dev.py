"""Run the generated local stock project. No live credentials or external services."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import definitions
import runner

ROOT = Path(__file__).resolve().parent
PAIR = """
cd /tmp
mkfifo requests replies
timeout -k 1s 20s bash -c 'exec /tmp/app --stdio <requests >replies' &
server=$!
status=0
timeout -k 1s 15s bash -c 'exec /tmp/app --client >requests <replies' || status=$?
wait "$server"
test "$status" = 0
"""


def check_entries(log, tools, stdio=False):
    # Discovery and listing consume the first two attempts in the client run.
    # An invalid SKU stays local in that run, so only two attempts reach the wire.
    expected = [f"entry {t['key']} {3 + 2*i if stdio else 1 + 3*i}" for i, t in enumerate(tools)]
    if log.decode().splitlines() != expected:
        raise ValueError("Unexpected handler entries or diagnostics. Check the actual dispatch path.")


def explain(config, binary, args):
    raw = args.arguments if args.arguments is not None else sys.stdin.read(65537)
    request = json.dumps({"tool": args.name, "raw": raw, "identity": args.identity}).encode() + b"\n"
    if len(raw.encode()) > 65536 or len(request) > 1048576:
        raise ValueError("Explanation input too large. Limit arguments to 64 KiB.")
    run = subprocess.run(runner.command(config, binary, "exec /tmp/app --explain"),
                         input=binary + request, capture_output=True, timeout=30, check=True)
    if run.stderr or len(run.stdout.splitlines()) != 1:
        raise ValueError("Unexpected dry-run activity")
    print("Dry run", run.stdout.decode().strip(), "· handler skipped · no permit issued")


def review(tools):
    return [{**t, **definitions.example(t), "proof": "unproved",
             "definitionSha256": runner.sha(definitions.compact(t).encode()),
             "obligations": [
                 f"dispatch {t['name']} only for key {t['key']} under {t['policy']}",
                 "preserve the validated SKU and bind it to the synthetic grant",
                 "return units satisfying outputSchema",
             ]} for t in tools]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, help_text in [
        ("doctor", "check Docker resources, architecture and pinned compiler"),
        ("test", "exercise server calls in memory and verify entry counts"),
        ("client", "run the Rattle client and server over isolated stdio"),
        ("serve", "serve MCP on stdin and stdout with the synthetic demo policy"),
        ("inspect", "show contracts, examples, grants and proof obligations"),
    ]:
        modes.add_parser(name, help=help_text)
    add = modes.add_parser("add", help="add one synthetic stock tool without overwriting existing files")
    add.add_argument("name")
    add.add_argument("--sku", required=True)
    add.add_argument("--units", required=True, type=int)
    dry = modes.add_parser("explain", help="evaluate synthetic arguments without dispatch")
    dry.add_argument("name")
    dry.add_argument("arguments", nargs="?", help="JSON object, defaults to stdin")
    dry.add_argument("--identity", choices=("demo", "untrusted"), default="demo")
    args = parser.parse_args()
    if args.mode == "doctor":
        return runner.doctor(ROOT)
    if args.mode == "add":
        definitions.add(ROOT, args.name, args.sku, args.units)
        print(f"Added tools/{args.name}.json. Run python3 dev.py test.")
        return
    start = time.monotonic()
    tools = definitions.load(ROOT / "tools")
    if args.mode == "inspect":
        print(json.dumps(review(tools), indent=2))
        return
    config = runner.pin(ROOT)
    binary = runner.build(ROOT, config, definitions.generate(tools))
    if args.mode == "serve":
        return runner.serve(config, binary)
    if args.mode == "explain":
        return explain(config, binary, args)
    stdio = args.mode == "client"
    script = PAIR if stdio else "exec timeout -k 1s 15s /tmp/app --test"
    run = subprocess.run(runner.command(config, binary, script), input=binary, capture_output=True, timeout=45)
    if run.returncode:
        raise ValueError(f"{args.mode} failed (exit {run.returncode}). Check contracts, policy and handler output.")
    check_entries(run.stderr, tools, stdio)
    if stdio:
        if run.stdout:
            raise ValueError("Unexpected output outside the stdio pipes")
        print("Rattle client discovery, success, local rejection and denial passed")
    else:
        print(run.stdout.decode(), end="")
    label = "entry" if len(tools) == 1 else "entries"
    print(f"{len(tools)} handler {label} verified in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Starter failed. {error}")
