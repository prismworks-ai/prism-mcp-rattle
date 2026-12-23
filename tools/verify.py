"""Verify the stock contracts, catalog, probes and stdio server inside isolated Linux containers."""
import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import NamedTemporaryFile

import client_cases
import draft_cases
import protocol_cases
import server_cases
import wire_cases

ROOT = Path(__file__).resolve().parents[1]
PIN = json.loads((ROOT / "toolchain.json").read_text())
REPORT = ROOT / "build/evidence.json"
SOURCES = ("src/conformance_client.rt", "src/conformance.rt", "src/extensions.rt", "src/deprecated.rt", "src/extension_tests.rt", "src/interactions.rt", "src/rounds.rt", "src/streams.rt", "src/interaction_tests.rt",
           "src/paging.rt", "src/cache.rt", "src/paging_tests.rt",
           "src/primitive_demo.rt", "src/primitives.rt", "src/primitive_wire.rt", "src/primitive_service.rt", "src/template.rt",
           "src/schema_tests.rt", "src/schema_eval.rt", "src/schema_rules.rt", "src/schema_uri.rt",
           "src/unicode_classes.rt", "src/decimal.rt", "src/pattern.rt", "src/client.rt", "src/client_io.rt", "src/client_demo.rt", "src/client_tests.rt",
           "src/testing.rt", "src/server.rt", "src/server_demo.rt", "src/replies.rt", "src/stdio.rt",
           "src/catalog_tests.rt", "src/catalog_demo.rt", "src/catalog.rt", "src/schema.rt", "src/main.rt", "src/envelope.rt", "src/probe.rt", "src/json.rt",
           "src/protocol.rt", "src/metadata.rt", "src/response.rt",
           "src/wire.rt", "src/framing.rt", "src/stock.rt", "proofs/Lib.antt")
FIXTURES = "docs/examples/stock.json"
INPUTS = (*SOURCES, draft_cases.FIXTURE, draft_cases.LICENSE, "tools/draft_cases.py", "tools/unicode_classes.py", FIXTURES, "tools/client_cases.py", "tools/client.py", "tools/server_cases.py", "tools/serve.py", "tools/protocol_cases.py", "tools/wire_cases.py", "src/lib.rt",
          "docs/schema/pin.json", "docs/schema/schema.ts", "docs/schema/schema.json", "toolchain.json", "tools/verify.py")
TARGET = "prism_mcp_rattle"
CONTROLS = {
    "registration": ("permits_stock", "registered && permitted", "permitted"),
    "permission": ("permits_stock", "registered && permitted", "registered"),
    "property_count": ("permits_stock", "fields == 1", "fields >= 1"),
    "sku_type": ("permits_stock", "&& string_sku &&", "&&"),
    "lower_bound": ("permits_stock", "codepoints > 0", "codepoints >= 0"),
    "upper_bound": ("permits_stock", "codepoints <= 32", "codepoints <= 33"),
    "absent_tool": ("decide_stock", "let Some(key) = catalog else { return None; };",
                    "let key = catalog.unwrap_or(0);"),
    "invalid_argument": ("decide_stock", "arguments.first() else { return None; };",
                         'arguments.first() else { return Some((key, "bad")); };'),
    "denied": ("decide_stock", "grant else { return None; };",
               "grant else { return Some((key, *sku)); };"),
    "tool_name": ("decide_stock", 'name == "stock.lookup"', "true"),
    "grant_key": ("decide_stock", "key == granted_key", "true"),
    "field_name": ("decide_stock", '*field == "sku"', "true"),
    "argument_count": ("decide_stock", "arguments.len()", "1"),
    "sku_length": ("decide_stock", "scalar_count(*sku)", "1"),
    "grant_value": ("decide_stock", "!same_sku(*sku, granted_sku)", "false"),
    "returned_key": ("decide_stock", "Some((key, *sku))", "Some((0, *sku))"),
    "returned_value": ("decide_stock", "Some((key, *sku))", 'Some((key, "other"))'),
}
CHECK = """
test "$(cat /opt/rattle/UPSTREAM_COMMIT)" = "$UPSTREAM"
echo "$COMPILER  /opt/rattle/bin/rattle" | sha256sum -c -
"""
COMPILE = f"""
mkdir /tmp/work
tar -xf - -C /tmp/work
timeout -k 5s 180s rattle-run --threads 2 --proved --name {TARGET} --build-only -o /tmp/example /tmp/work
sha256sum /tmp/example
"""


def snapshot():
    files = {}
    for name in INPUTS:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular project file at {name}")
        files[name] = path.read_bytes()
    if hashlib.sha256(files[draft_cases.LICENSE]).hexdigest() != "837402bd25fad9b704265801ca3f92566a98157c1f9a7acd6f446299ba1c305a":
        raise ValueError("Draft test license mismatch")
    if json.loads(files["toolchain.json"]) != PIN:
        raise ValueError("Toolchain changed while preparing the build")
    schema_pin = json.loads(files["docs/schema/pin.json"])
    source_hash = hashlib.sha256(files["docs/schema/schema.ts"]).hexdigest()
    if (source_hash != schema_pin["typescript"] or
            hashlib.sha256(files["docs/schema/schema.json"]).hexdigest() != schema_pin["jsonSchema"]):
        raise ValueError("Schema digest mismatch. Review docs/schema/pin.json")
    if f"//! Source SHA-256 {source_hash}".encode() not in files["src/wire.rt"].splitlines():
        raise ValueError("Generated wire descriptors have a different source. See docs/schema/README.md")
    return files


def hashes(files):
    return {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}


def archive(files, probe=False):
    """Stream only declared compiler inputs. Never mount the checkout into Docker."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as bundle:
        inputs = {name: files[name] for name in SOURCES}
        if probe:
            inputs["draft.txt"] = draft_cases.payload(files[draft_cases.FIXTURE])[0]
            inputs["cases.jsonl"] = wire_cases.payload(files[FIXTURES])
            inputs["server.txt"] = server_cases.payload(files[FIXTURES])
            inputs["protocol.txt"] = protocol_cases.payload(files[FIXTURES])
        for name, body in inputs.items():
            entry = tarfile.TarInfo(name)
            entry.mode = 0o444
            entry.size = len(body)
            bundle.addfile(entry, io.BytesIO(body))
    return data.getvalue()


def docker_command(script, interactive):
    cmd = [
        "docker", "run", "--rm", "--platform", PIN["platform"], "--network", "none",
        "--cap-drop", "ALL", "--security-opt=no-new-privileges", "--read-only",
        "--tmpfs", "/tmp:rw,exec,size=1024m", "--user", "1000:1000", "-e", "HOME=/tmp",
        "--memory=6g", "--cpus=4", "-e", "UPSTREAM=" + PIN["upstream"],
        "-e", "COMPILER=" + PIN["compiler_sha256"],
    ]
    if interactive:
        cmd.append("-i")
    return cmd + [PIN["image"], "bash", "-ec", script]


def run(script, files=None, *, probe=False):
    result = subprocess.run(docker_command(CHECK + script, files is not None),
                            input=archive(files, probe) if files is not None else None,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    result.stdout = result.stdout.decode("utf-8", errors="replace")
    return result


def require_success(result):
    if result.returncode:
        raise RuntimeError(result.stdout or f"Container exited {result.returncode}")
    return result.stdout


def mutate(source, control):
    function, before, after = control
    start = source.index("\n{\n", source.index("pub fn " + function))
    end = source.index("\n}", start)
    if source[start:end].count(before) != 1:
        raise ValueError(f"Expected one guard matching {before!r} in {function}")
    return source[:start] + source[start:end].replace(before, after) + source[end:]


def rejected(result, function):
    # A syntax error, failed pull, timeout or failed assertion is not evidence.
    diagnostic = f"error: `stock-{function}` has goals that its tactic doesn't prove"
    return (result.returncode == 1 and diagnostic in result.stdout.splitlines()
            and "goal returns" in result.stdout and result.stdout.rstrip().endswith("\nfound 1 error"))


def check_single_use(files):
    path = "src/catalog_demo.rt"
    demo = files[path].decode()
    first = "let output = permit.invoke(11).unwrap();"
    second = "let _ = permit.invoke(12);"
    if demo.count(first) != 1:
        raise ValueError("Expected a single tutorial invocation")
    line = demo[:demo.index(first)].count("\n") + 1
    changed = demo.replace(first, first + "\n    " + second)
    result = run(COMPILE, {**files, path: changed.encode()})
    log = result.stdout
    if not (result.returncode == 1 and "error: this value may have been moved" in log.splitlines()
            and f"--> /tmp/work/{path}:{line + 1}:" in log and second in log
            and f"note: the move is at /tmp/work/{path}:{line}:" in log and first in log
            and log.rstrip().endswith("\nfound 1 error")):
        raise RuntimeError(f"Expected a move error on the second permit invocation\n{log}")
    print("Catalog: compiler rejected permit reuse", flush=True)


def report_fields(files):
    return {"optional_checks": ["registration", "negotiation", "dispatch", "roots", "sampling", "log"],
            "interaction_checks": ["form", "url", "retry", "replay", "subscriptions", "disconnect", "slow_reader"],
            "pagination_checks": ["tools/list", "resources/list", "resources/templates/list", "prompts/list"],
            "primitive_methods": ["resources/list", "resources/templates/list", "resources/read",
                                  "prompts/list", "prompts/get", "completion/complete"],
            "in_memory_checks": ["output", "tool_error", "protocol_error"],
            "client_scenarios": list(client_cases.SCENARIOS),
            "stdio_cases": len(list(server_cases.cases(files[FIXTURES]))),
            "protocol_cases": len(list(protocol_cases.cases(files[FIXTURES]))),
            "draft_cases": files[draft_cases.FIXTURE].count(b"\n"),
            "probe_cases": len(list(wire_cases.cases(files[FIXTURES]))),
            "catalog_checks": ["typed_invocation", "reject_permit_reuse"],
            "rule": "V1", "target": TARGET, "inputs": hashes(files), "toolchain": PIN,
            "controls_rejected": {name: item[0] for name, item in CONTROLS.items()}}


def check_example_output(output):
    # Docker can deliver stdout and stderr in either order. The script emits
    # both captures on one stream after the process has finished.
    _, start, example = output.partition("EXAMPLE\n")
    stdout, separator, stderr = example.partition("MARKERS\n")
    if (not start or not separator or stderr != "stock-handler-entry\n"
            or stdout != ("extensions: ok\ninteractions: ok\npagination: ok\nprimitives: ok\n"
                          "client: ok\ncatalog: ok\nserver: ok\nwire: ok\nframing: ok\nstock: ok\n")):
        raise RuntimeError(output)


def example(files):
    print("Checking V1, the catalog, wire probes and stdio server and client...", flush=True)
    script = COMPILE + """
status=0
timeout -k 2s 15s /tmp/example > /tmp/example.out 2> /tmp/example.err || status=$?
echo EXAMPLE
cat /tmp/example.out
echo MARKERS
cat /tmp/example.err
if [ "$status" -ne 0 ]; then exit "$status"; fi
echo DRAFT
timeout -k 2s 30s /tmp/example --draft < /tmp/work/draft.txt
echo PROBE
timeout -k 2s 30s /tmp/example --probe < /tmp/work/cases.jsonl
echo PROTOCOL
timeout -k 2s 30s /tmp/example --protocol < /tmp/work/protocol.txt
""" + server_cases.SCRIPT + client_cases.SCRIPT
    result = run(script, files, probe=True)
    output, marker, observations = result.stdout.partition("DRAFT\n")
    if result.returncode or not marker:
        raise RuntimeError(f"Example or probe failed (exit {result.returncode})\n{output[:2500]}{observations[-1000:]}")
    digest = re.search(r"^([0-9a-f]{64})  /tmp/example$", output, re.M)
    if not digest:
        raise RuntimeError(output)
    check_example_output(output)
    print(output, end="", flush=True)
    answers, marker, observations = observations.partition("PROBE\n")
    if not marker:
        raise RuntimeError("Missing draft results")
    count = draft_cases.check(files[draft_cases.FIXTURE], answers)
    print(f"Draft 2020-12: {count} validation cases passed", flush=True)
    observations, marker, protocol = observations.partition("PROTOCOL\n")
    if not marker:
        raise RuntimeError("Protocol checks did not run")
    count = wire_cases.check(files[FIXTURES], observations)
    print(f"JSON probe: {count} cases passed", flush=True)
    protocol, marker, stdio = protocol.partition("STDIO\n")
    if not marker:
        raise RuntimeError("Stdio checks did not run")
    count = protocol_cases.check(files[FIXTURES], protocol)
    print(f"Protocol probe: {count} cases passed", flush=True)
    stdio, marker, clients = stdio.partition("CLIENTS\n")
    if not marker:
        raise RuntimeError("Client checks did not run")
    count = server_cases.check(files[FIXTURES], stdio)
    print(f"Stdio server: {count} cases passed and truncated EOF rejected", flush=True)
    print(f"Rattle client: {client_cases.check(clients)} supervised scenarios passed", flush=True)
    return digest[1]


def verify():
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.unlink(missing_ok=True)
    files = snapshot()
    executable_hash = example(files)
    check_single_use(files)
    original = files["src/stock.rt"].decode("utf-8")
    # Each control needs only the unchanged stock proof harness. Avoid
    # recompiling unrelated transport and schema modules for every mutation.
    controls = {**files, "src/main.rt": b'#![dialect(Rust)]\nmod stock;\nfn main() {}\n'}
    require_success(run(COMPILE, controls))
    for label, control in CONTROLS.items():
        changed = mutate(original, control).encode("utf-8")
        result = run(COMPILE, {**controls, "src/stock.rt": changed})
        if not rejected(result, control[0]):
            raise RuntimeError(f"{label} did not fail at the expected proof goal\n{result.stdout}")
        print(f"Rejected mutation: {label} ({control[0]})", flush=True)
    if snapshot() != files:
        raise RuntimeError("Inputs changed during verification")
    report = dict(report_fields(files), executable_sha256=executable_hash)
    with NamedTemporaryFile("w", dir=REPORT.parent, encoding="utf-8", delete=False) as temp:
        json.dump(report, temp, indent=2)
        temp.write("\n")
    Path(temp.name).replace(REPORT)
    print("Recorded V1 evidence for the decoded stock decision in build/evidence.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--example", action="store_true", help="run the proved example without mutation tests or a report")
    modes.add_argument("--doctor", action="store_true", help="check the pinned compiler and run its proved hello")
    args = parser.parse_args()
    try:
        if args.doctor:
            print(require_success(run("uname -sm; timeout -k 5s 180s rattle-run --threads 2 --proved /opt/rattle/examples/hello.rt")), end="")
        elif args.example:
            example(snapshot())
            print("Skipped mutation tests. No evidence written.")
        else:
            verify()
    except subprocess.TimeoutExpired:
        sys.exit("Docker timed out after 300 seconds. Check the daemon and pre-pull the pinned image.")
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))
