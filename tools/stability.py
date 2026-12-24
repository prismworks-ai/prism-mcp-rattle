"""Check the reviewed SDK surface, protocol matrix and optional local evidence."""
import argparse
import hashlib
import json
import re
import sys
import tarfile
from pathlib import Path

import api_docs
import peer_checks
import verify


def check(ok, message):
    if not ok:
        raise ValueError(message)


def surface(files):
    """Read the documented declaration subset used by this SDK, without running a baseline."""
    exports = {}
    modules = re.findall(r"^pub mod (\w+);$", files["src/lib.rt"].decode(), re.M)
    for module in modules:
        source = files[f"src/{module}.rt"].decode()
        if module == "stock":
            for item in api_docs.BLOCK.finditer(source):
                _, signature, name, contract = item.groups()
                exports[f"stock::{name}"] = " ".join((signature + " " + contract).split())
            continue
        for match in api_docs.DECLARATION.finditer(source):
            _, _, kind, name = match.groups()
            start = match.start(2)
            owner = module
            if kind == "fn":
                signature = source[start:source.index(" {", start)]
                if source[source.rfind("\n", 0, start) + 1:start]:
                    blocks = re.findall(r"^impl(?:<[^>\n]*>)? (\w+)[^\n]*\{", source[:start], re.M)
                    check(blocks, f"Unknown owner for {module}::{name}")
                    owner += "::" + blocks[-1]
            else:
                signature = api_docs.type_signature(source, start, kind)
                signature = re.sub(r"(?m)^\s*///.*$", "", signature)
                signature = source[match.end(1):start] + signature
            key = f"{owner}::{name}"
            check(key not in exports, f"Duplicate symbol {key}")
            exports[key] = " ".join(signature.split())
    return dict(sorted(exports.items()))


def delta(old, new):
    return {"added": sorted(new.keys() - old.keys()),
            "removed": sorted(old.keys() - new.keys()),
            "changed": sorted(k for k in old.keys() & new.keys() if old[k] != new[k])}


def baseline(path, expected):
    import preview
    data = path.read_bytes()
    check(preview.sha(data) == expected, "Unexpected baseline archive digest")
    members = preview.read_tar(data, compressed=True)
    return surface({name.split("/", 1)[1]: body for name, body in members.items() if "/src/" in name})


def matrix(source, revision):
    inventory = json.loads(source["docs/schema/inventory.json"])
    check(inventory["revision"] == revision and
          inventory["source"] == hashlib.sha256(source["docs/schema/schema.ts"]).hexdigest(), "Wrong schema pin")
    rows = [line.split("|")[1:-1] for line in source["docs/stability.md"].decode().splitlines()
            if line.startswith("| `")]
    check(all(len(row) == 4 and all(cell.strip() for cell in row) for row in rows),
          "Each wire row needs both roles and evidence")
    methods = [row[0].strip() for row in rows]
    expected = ["`" + entry["method"] + "`" for entry in inventory["methods"]]
    check(sorted(methods) == sorted(expected) and len(set(methods)) == len(methods),
          "Review missing, duplicate or unrecognized wire rows")


def review(source, version, previous=None):
    record = json.loads(source["docs/api-review.json"])
    check(record["candidate"] == version and record["revision"] == json.loads(
        source["docs/schema/pin.json"])["revision"], "Review candidate and protocol pins")
    check(record["inventory_sha256"] == hashlib.sha256(source["docs/schema/inventory.json"]).hexdigest(),
          "Recheck wire directions and result shapes")
    matrix(source, record["revision"])
    exports = surface(source)
    changes = delta(record["exports"], exports)
    check(not any(changes.values()), f"Unreviewed API drift {changes}")
    migration = record["migration"]
    check(set(migration) == {"added", "removed", "changed"} and
          all(v == sorted(set(v)) for v in migration.values()) and
          set(migration["added"] + migration["changed"]) <= exports.keys() and
          not set(migration["removed"]) & exports.keys() and
          not set(migration["added"]) & set(migration["changed"]), "Invalid migration entries")
    if previous is not None:
        old = baseline(previous, record["baseline_sha256"])
        check(delta(old, exports) == record["migration"], "Baseline migration differs")
    return len(exports)


def optional(source, digest, remote, compat):
    import preview
    # Derive the path sets from the allowlist. Never accept a report's own selection.
    common = {p for p in source if p.startswith("tools/remote/") and p.endswith(".py")}
    common.update(("tools/launch.py", "tools/peer/package-lock.json", "tools/remote/requirements.txt"))
    paths = common | {"tools/remote/requirements.in", "tools/peer/remote.mjs", "tools/peer/remote-server.mjs"}
    others = common | {p for p in preview.COMPAT if p.startswith("tools/")}
    for report, names in ((remote, paths), (compat, others)):
        check(report["executable_sha256"] == digest and report["inputs"] ==
              {p: preview.sha(source[p]) for p in names}, "Stale optional inputs or executable")
    check(compat["pins"] == json.loads(source["tools/compat/pins.json"]) and
          compat.get("recovery") == {"handler_entries_by_host": [0, 0, 1, 0, 1, 0], "reclaimed_slots": 4} and
          compat.get("cancellation") == {"entries": [0, 1, 1, 1], "stopped": [0, 1, 0, 1], "reaped": 4} and
          compat.get("overload") == {"peak": 2, "deferred": 3, "store_error": -32000,
                                     "entries": [0, 1, 1, 1], "reaped": 4} and
          compat.get("fairness") == {"claims": 10, "total_wait_ms": 90180, "max_wait_ms": 30020,
                                     "worker_errors": 0, "arrivals": 5, "reaped": 10} and
          compat["unit_tests"] == {"legacy": 4, "tasks": 54} and compat["live"] == [
              "labels revision 1", "disabled paths", "roots, sampling and logging",
              "protected tasks with SQLite", "official legacy client", "official legacy server"],
          "Incomplete compatibility suite")
    check(remote["profile"] == "synthetic loopback" and remote["boundary_tests"] == 14 and
          remote["revision"] == json.loads(source["docs/schema/pin.json"])["revision"] and
          remote["typescript"] == compat["pins"]["typescript"] == peer_checks.VERSION and
          remote["checks"] == [
              "Rattle synchronous methods, paging and progress", "disconnect stopped handler",
              "TLS and authorization code with PKCE", "two approvals and subscription close",
              "two pools, overload, lost state and failover", "stock restart and header mirrors",
              "official client interactions", "official server cancellation"], "Incomplete HTTP suite")
    pins = dict(re.findall(r"^([\w-]+)(?:\[.*?\])?==(\S+)$",
                           source["tools/remote/requirements.in"].decode().lower(), re.M))
    check({k.lower(): v for k, v in remote["packages"].items()} == pins, "HTTP dependency drift")


def main():
    import preview
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="verify the migration from the pinned older source tar.gz")
    parser.add_argument("--evidence", action="store_true", help="require the four local reports and both packages")
    args = parser.parse_args()
    source = preview.collect(verify.ROOT, preview.SOURCE)
    count = review(source, preview.VERSION, args.baseline)
    page = api_docs.page_for(verify.snapshot())
    check(count == page.count("<article "), "Reference and reviewed symbol counts differ")
    print(f"{preview.VERSION} · {count} reviewed symbols · protocol matrix matches inventory")
    if args.evidence:
        snapshot = preview.inputs()
        check(snapshot[0] == source, "Inputs changed during review")
        optional(source, snapshot[2], *(json.loads((verify.ROOT / f"build/{name}-evidence.json").read_bytes())
                                       for name in ("remote", "compat")))
        preview.check(preview.DEST, snapshot)
        print("Core, stdio peer, HTTP and compatibility evidence match.")
    print("Decision · research preview. No conformance or production claim.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, tarfile.TarError, EOFError) as error:
        sys.exit(f"Review failed · {error}")
