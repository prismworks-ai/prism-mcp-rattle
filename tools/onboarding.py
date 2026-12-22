"""Rehearse the public starter in a new directory. No installed Rattle SDK needed."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]


def run(root, *args, expect=None, reject=False):
    result = subprocess.run(args, cwd=root, capture_output=True, timeout=360, text=True)
    if (result.returncode != 0) != reject or (expect and expect not in result.stdout + result.stderr):
        raise RuntimeError(f"Unexpected result from {args[0]} {args[1]}.\n{result.stdout}\n{result.stderr}")
    print(result.stdout.strip() if not reject else "Unsupported keyword rejected", flush=True)
    return result.stdout


def exercise(project, count, peer):
    suffix = "entry" if count == 1 else "entries"
    run(project, sys.executable, "dev.py", "test", expect=f"{count} handler {suffix} verified")
    if peer:
        run(project, "npm", "test", expect="Official client passed listing")
    run(project, sys.executable, "dev.py", "client", expect=f"{count} handler {suffix} verified")


def rehearse(peer):
    start = time.monotonic()
    run(ROOT, sys.executable, "tools/kit.py", "doctor", expect="Compiler smoke test passed")
    ready = time.monotonic()
    with TemporaryDirectory(prefix="prism-onboarding-") as work:
        project = Path(work).resolve() / "Stock example"
        run(ROOT, sys.executable, "tools/kit.py", "new", str(project))
        run(project, sys.executable, "dev.py", "test", expect="1 handler entry verified")
        first = time.monotonic()
        print(f"Setup {ready-start:.2f}s. Scaffold through first passing in-memory run {first-ready:.2f}s.",
              flush=True)
        for raw, identity, expected in [
            ('{"sku":"A17"}', "demo", "would-allow"),
            ('{"sku":17}', "demo", "/arguments/sku type"),
            ('{"sku":"PRIVATE_TEST"}', "demo", "denied"),
            ('{"sku":"A17"}', "untrusted", "denied"),
            ('{"sku":"A17","sku":"PRIVATE_TEST"}', "demo", "invalid-json"),
        ]:
            text = run(project, sys.executable, "dev.py", "explain", "stock.lookup", raw,
                       "--identity", identity, expect=expected)
            if "no permit issued" not in text or "PRIVATE_TEST" in text:
                raise RuntimeError("Unexpected explanation")
        if peer:
            run(project, "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
            run(project, "npm", "test", expect="Official client passed listing")
        run(project, sys.executable, "dev.py", "client", expect="1 handler entry verified")
        run(project, sys.executable, "dev.py", "add", "stock.reserved", "--sku", "B42", "--units", "2")
        exercise(project, 2, peer)
        # A stale cached app must never mask a new unsupported rule.
        path = project / "tools/stock.reserved.json"
        definition = json.loads(path.read_text())
        definition["inputSchema"]["properties"]["sku"]["pattern"] = "^B"
        path.write_text(json.dumps(definition))
        run(project, sys.executable, "dev.py", "test", expect="unsupported rule 'pattern'", reject=True)
    print("Clean onboarding passed" + (" with the official client" if peer else " without Node.js"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-peer", action="store_true", help="install the locked optional SDK and test both catalogs")
    try:
        rehearse(parser.parse_args().with_peer)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
