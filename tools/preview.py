"""Assemble unsigned source and Linux amd64 preview archives for local review."""
import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import api_docs
import kit
import launch
import peer_checks
import stability
import verify

VERSION = "0.1.0-preview.23"
NAME = "prism-mcp-rattle-" + VERSION
DEST = verify.ROOT / "build/preview" / VERSION
SDK_LICENSE = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
UNICODE_LICENSE = "e7a93b009565cfce55919a381437ac4db883e9da2126fa28b91d12732bc53d96"
MCP_LICENSE = "0382b0057770ca05e9c350a50aa3b1c1fea84da0bc81d723bf00b9aa841be58a"
RATTLE_NOTICES = "89ebbad9ca075ea3795f471d3075c2f7b15151cb77f86cec904e1a500c0df291"
# No recursive workspace copies. Keep this independent of Git staging and ignores.
REMOTE = ("docs/remote.md", "tools/peer/remote.mjs", "tools/peer/remote-server.mjs",
          "tools/remote/__init__.py", "tools/remote/__main__.py", "tools/remote/auth.py",
          "tools/remote/client.py", "tools/remote/fixture.py", "tools/remote/server.py",
          "tools/remote/wire.py", "tools/remote/workers.py", "tools/remote/test_remote.py",
          "tools/remote/requirements.in", "tools/remote/requirements.txt")
COMPAT = ("docs/compatibility.md", "tools/peer/legacy.mjs", "tools/compat/__init__.py",
          "tools/compat/__main__.py", "tools/compat/cancellation.py", "tools/compat/recovery.py",
          "tools/compat/fairness.py", "tools/compat/legacy.py", "tools/compat/overload.py",
          "tools/compat/store.py", "tools/compat/tasks.py",
          "tools/compat/pins.json", "tools/compat/test_legacy.py", "tools/compat/test_tasks.py")
REVIEW = ("tools/peer/task-server.mjs", "tools/task_peer.py",
          "tools/referee/__init__.py", "tools/referee/__main__.py", "tools/referee/client.py",
          "tools/referee/oauth.py", "tools/referee/test_client.py", "tools/conformance.py", "tools/task_conformance.py", "tools/test_conformance.py", "tools/referee/package.json",
          "tools/referee/package-lock.json", "docs/conformance.md", "docs/stability.md", "docs/api-review.json", "tools/rehearsal.py",
          "tools/stability.py", "tools/test_stability.py")
SOURCE = (*REVIEW, *COMPAT, *REMOTE, *verify.INPUTS, *peer_checks.INPUTS, *kit.INPUTS,
          ".bazelversion", ".gitattributes", ".gitignore", "BUILD.bazel", "MODULE.bazel",
          "LICENSE", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "CHANGELOG.md",
          "README.md", "NOTICE.md", "notices/MCP-LICENSE", "notices/UNICODE-LICENSE", "docs/preview.md",
          "docs/runtime.md", "docs/interactions.md", "docs/pagination.md", "docs/primitives.md", "docs/json-schema.md", "docs/architecture.md", "docs/catalog.md", "docs/client.md",
          "docs/developer-experience.md", "docs/examples/check.py", "docs/implementation-plan.md",
          "docs/operations.md", "docs/peer.md", "docs/project-overview.md", "docs/protocol.md",
          "docs/schema/README.md", "docs/schema/inventory.json", "docs/server.md",
          "docs/setup.md", "docs/tooling.md", "docs/verification.md", "docs/wire-decisions.md",
          "tools/api_docs.py", "tools/launch.py", "tools/peer/interaction.mjs", "tools/preview.py",
          "tools/test_preview.py", "tools/test_tools.py", "tools/schema/compare.mjs", "tools/schema/alignment.mjs",
          "tools/schema/generate.mjs", "tools/schema/inventory.mjs", "tools/schema/package-lock.json",
          "tools/schema/package.json", "tools/schema/parse.mjs", "tools/schema/schema.test.mjs")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def validate_name(name, seen):
    if (not re.fullmatch(r"[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*", name)
            or any(part in (".", "..") for part in name.split("/"))
            or name.lower() in seen):
        raise ValueError(f"Unsafe or duplicate path {name!r}")
    seen.add(name.lower())


def collect(root, names):
    files, seen = {}, set()
    for name in names:
        validate_name(name, seen)
        path = root / name
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError(f"Expected regular file {name}")
        files[name] = path.read_bytes()
    return files


def reports(files):
    try:
        raw = collect(verify.ROOT, ["build/evidence.json", "build/peer.json"])
    except ValueError as error:
        raise ValueError("Run the full verifier and TypeScript peer suite first") from error
    proof = json.loads(raw["build/evidence.json"])
    peer = json.loads(raw["build/peer.json"])
    if not isinstance(proof, dict) or proof.get("executable_sha256") is None:
        raise ValueError("Missing executable hash")
    digest = proof["executable_sha256"]
    if proof != dict(verify.report_fields(files), executable_sha256=digest):
        raise ValueError("Stale verification report. Run python3 tools/verify.py")
    if (not isinstance(peer, dict) or set(peer) != {"inputs", "result"}
            or peer["inputs"] != peer_checks.hashes(files)
            or not peer_checks.matches(peer["result"], digest)):
        raise ValueError("Stale or inconsistent peer report. Run npm --prefix tools/peer test")
    return digest, proof, peer


def read_tar(data, compressed=False):
    # No extractall. Reject links, special files, aliases and unexpected payload sizes.
    result, seen, total = {}, set(), 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz" if compressed else "r:") as archive:
        for member in archive:
            validate_name(member.name, seen)
            if member.isdir() and not compressed:
                continue
            total += member.size
            if (member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.size < 0
                    or total > 64 * 1024 * 1024 or len(seen) > 2048):
                raise ValueError(f"Invalid member {member.name}")
            result[member.name] = archive.extractfile(member).read()
    return result


def rebuild(files):
    # stdout carries only the tar stream. Keep compiler diagnostics on stderr.
    script = ("{\n" + verify.CHECK + verify.COMPILE + "} >&2\n"
              "tar -cf - -C /tmp example -C /opt/rattle LICENSE NOTICE notices\n")
    run = subprocess.run(verify.docker_command(script, True), input=verify.archive(files),
                         stdout=subprocess.PIPE, check=True, timeout=300)
    parts = read_tar(run.stdout)
    binary = parts.pop("example")
    return binary, parts


def dependencies(source):
    packages = {}
    for project in ("schema", "peer", "referee", "starter"):
        directory = "starter" if project == "starter" else f"tools/{project}"
        lock = json.loads(source[f"{directory}/package-lock.json"])
        packages[project] = [
            {"package": path.removeprefix("node_modules/"), "version": metadata["version"],
             "license": metadata["license"], "integrity": metadata["integrity"]}
            for path, metadata in sorted(lock["packages"].items()) if path
        ]
    return {"sdk_license": "Apache-2.0", "sdk_license_sha256": sha(source["LICENSE"]),
            "draft_suite": {"revision": verify.draft_cases.REVISION, "license": verify.draft_cases.LICENSE},
            "unicode_classes": "16.0.0",
            "optional_protocols": json.loads(source["tools/compat/pins.json"]),
            "optional_http_lock_sha256": sha(source["tools/remote/requirements.txt"]),
            "development_only": packages, "runtime_image": launch.RUNTIME,
            "build_toolchain": verify.PIN, "mcp": json.loads(source["docs/schema/pin.json"])}


def inputs():
    source = collect(verify.ROOT, SOURCE)
    stability.review(source, VERSION)
    if sha(source["LICENSE"]) != SDK_LICENSE:
        raise ValueError("Review the SDK license pin")
    if sha(source["notices/UNICODE-LICENSE"]) != UNICODE_LICENSE:
        raise ValueError("Review the Unicode license pin")
    if sha(source["notices/MCP-LICENSE"]) != MCP_LICENSE:
        raise ValueError("Review the MCP license pin")
    files = verify.snapshot()
    if any(source[name] != data for name, data in files.items()):
        raise ValueError("Source changed during snapshot")
    digest, proof, peer = reports(files)
    identity = sha(encoded(verify.hashes(source)))
    index = f"""# Prism MCP Rattle {VERSION} · local evidence

Research preview for Linux amd64. Unsigned. Original SDK material is licensed under Apache-2.0.

| Check | Evidence and scope |
| --- | --- |
| Source snapshot | SHA-256 of the canonical source hash map `{identity}` |
| Executable | `{digest}` shared by the rebuild and both reports |
| Stock decision | [V1 and V1a](verification.json) over decoded stock inputs with {len(proof['controls_rejected'])} rejected mutations. The compiler also rejected permit reuse. |
| Optional compatibility | {len(proof['optional_checks'])} native checks. Run Tasks and legacy matrices separately from source as described in docs/compatibility.md. |
| Interactions | {len(proof['interaction_checks'])} local check groups. Rattle peers exercised form and URL decisions followed by graceful subscription close. |
| Paged lists | {len(proof['pagination_checks'])} list methods tested in memory. Both discovery-first SDK peers walked two tool pages. |
| Synchronous operations | {len(proof['primitive_methods'])} resource, prompt and completion methods. Both roles checked all five content kinds. |
| JSON Schema | {proof['draft_cases']} Draft 2020-12 validation cases from the pinned suite, with profile exclusions described in the source guide. |
| Executable tests | {proof['probe_cases']} JSON, {proof['protocol_cases']} protocol and {proof['stdio_cases']} stdio cases, plus truncated EOF rejection |
| Rattle client | {len(proof['client_scenarios'])} locally supervised stdio scenarios including cancellation, expiry and process cleanup. |
| Official SDK peers | [TypeScript client and server {peer_checks.VERSION}](peer.json) on MCP {peer_checks.REVISION}, direct and discovery-first. Three tool entries in seven stock attempts, plus {len(peer_checks.PRIMITIVES)} primitive requests and {len(peer_checks.HANDLED)} additional entries per session. Two invalid attempts stop locally in the Rattle client. |
| Reproduction | [Dependency inventory](dependencies.json), [source digests](source.json) and [API reference](api.html) |

API stability deferred. The source package includes docs/stability.md and the reviewed API snapshot.
The optional HTTP checks run separately from the source directory. See docs/remote.md.
The packaged example runs six stock exchanges under the isolated launcher. Handler dispatch,
schema compilation and the second tool have executable tests only. There is no general MCP
conformance, independent build attestation or production support. See the package README and
notices before use.
"""
    evidence = {"evidence/index.md": index.encode(), "evidence/api.html": api_docs.page_for(files).encode(),
                "evidence/verification.json": encoded(proof), "evidence/peer.json": encoded(peer),
                "evidence/source.json": encoded(verify.hashes(source)),
                "evidence/dependencies.json": encoded(dependencies(source))}
    return source, files, digest, evidence


def pack(profile, files):
    root = NAME + "-" + profile
    manifest = {"name": NAME, "profile": profile, "files": verify.hashes(files),
                "runtime": launch.RUNTIME if profile == "linux-amd64" else None}
    output = io.BytesIO()
    seen = set()
    with gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted([*files.items(), ("manifest.json", encoded(manifest))]):
                validate_name(name, seen)
                member = tarfile.TarInfo(root + "/" + name)
                member.mode = 0o755 if name == launch.BINARY else 0o644
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
    return output.getvalue()


def assemble(source, files, digest, evidence, binary, notices):
    if sha(binary) != digest:
        raise ValueError("Rebuild differs from verified executable")
    if sha(json.dumps(verify.hashes(notices), sort_keys=True).encode()) != RATTLE_NOTICES:
        raise ValueError("Incomplete or changed toolchain notices")
    runtime = {"launch.py": source["tools/launch.py"], "README.md": source["docs/runtime.md"],
               "LICENSE": source["LICENSE"], "NOTICE.md": source["NOTICE.md"], "notices/MCP-LICENSE": source["notices/MCP-LICENSE"],
               "notices/UNICODE-LICENSE": source["notices/UNICODE-LICENSE"],
               launch.BINARY: binary, launch.FIXTURE: files[verify.FIXTURES], **evidence}
    runtime.update({"notices/rattle/" + path: data for path, data in notices.items()})
    bundles = {NAME + "-source.tar.gz": pack("source", {**source, **evidence}),
               NAME + "-linux-amd64.tar.gz": pack("linux-amd64", runtime)}
    bundles["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(bundles.items())).encode()
    return bundles


def check(directory, snapshot):
    root = NAME + "-linux-amd64"
    tar = collect(directory, [root + ".tar.gz"])[root + ".tar.gz"]
    files = read_tar(tar, compressed=True)
    prefix = root + "/notices/rattle/"
    notices = {k[len(prefix):]: v for k, v in files.items() if k.startswith(prefix)}
    binary = files[root + "/" + launch.BINARY]
    expected = assemble(*snapshot, binary, notices)
    if collect(directory, expected) != expected:
        raise ValueError("Archive or checksums differ from current source and evidence")
    print(f"Verified both {VERSION} archives and checksums.")


def build(directory):
    snapshot = inputs()
    binary, notices = rebuild(snapshot[1])
    bundles = assemble(*snapshot, binary, notices)
    launch.demo(binary, snapshot[1][verify.FIXTURES])
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / VERSION
        stage.mkdir()
        for name, body in bundles.items():
            (stage / name).write_bytes(body)
        if inputs() != snapshot:
            raise ValueError("Inputs changed during packaging")
        check(stage, snapshot)
        if directory.exists():
            check(directory, snapshot)
        else:
            stage.rename(directory)
    print(f"Local review artifacts in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare archives with live inputs and reports offline")
    parser.add_argument("--output", type=Path, default=DEST, help="new or byte-identical output directory")
    args = parser.parse_args()
    try:
        target = args.output.absolute()
        if target.resolve() != target:
            raise ValueError("Use a direct path without symlinks")
        if args.check:
            check(target, inputs())
        else:
            build(target)
    except (OSError, KeyError, TypeError, ValueError, tarfile.TarError, EOFError, subprocess.SubprocessError) as error:
        sys.exit(f"Preview failed: {error}")
