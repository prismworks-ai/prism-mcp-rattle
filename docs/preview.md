# Package and evaluate the research preview

Run the [Tasks client checks](peer.md#tasks-client-interoperability) directly from source. Use the matching source and runtime archives for [queue fairness](compatibility.md#schedule-the-oldest-ready-task), [overload protection](compatibility.md#worker-limits-and-overload), [cancellation and shutdown](compatibility.md#cancellation-and-shutdown), [Tasks recovery](compatibility.md#recovery-and-expiry) and the [optional Tasks server suite](conformance.md#optional-tasks).

Download [v0.1.0-preview.23 from GitHub Releases](https://github.com/prismworks-ai/prism-mcp-rattle/releases/tag/v0.1.0-preview.23). Package version, MCP revision `2026-07-28` and the stock example's server identity `0.1.0` are separate. The archives are unsigned. Original project material uses [Apache-2.0](../LICENSE). Independent build qualification remains open. Use synthetic data only.

The source package includes the [synchronous operation examples](primitives.md), [paging and cache guide](pagination.md) and [interactions](interactions.md). Pair the source with the matching runtime for [loopback HTTP and the protected demo](remote.md). The [compatibility matrix](compatibility.md) uses the same pair for registered queries, deprecated input, durable Tasks and legacy stdio. The optional HTTP dependencies install separately. The runtime launcher defaults to the stock demo. The [interaction fixture](peer.md#check-interactions-against-a-packaged-server) selects a separate test profile. Review the new `Reply`, `Challenge` and `Decision` variants and discovery flags before upgrading clients that use exhaustive matching or construct `Features` directly.

Read the [stability decision and migration guide](stability.md) before upgrading. Preview.11 corrects HTTP request metadata errors and includes the offline API review tooling. Preview.12 adds licensing, contribution guidance and project checks. Preview.13 adds [server conformance fixtures](conformance.md) and changes the executable. Preview.14 adds the [client referee](conformance.md#run-the-client-scenarios). Preview.15 bundles both [pinned schema inputs](schema/README.md) and updates numeric validation. Preview.16 changes [input retry handling](interactions.md#retry-with-a-fresh-request-id). Preview.23 adds [optional Tasks scheduling](compatibility.md#schedule-the-oldest-ready-task) and stricter [header validation](remote.md#custom-header-values). Back up any existing Tasks database with the host stopped before upgrade. The reviewed Rattle declarations are unchanged. Use matching source and runtime versions.

## Choose a package

| Archive suffix | Contents | How to start |
| --- | --- | --- |
| `-source.tar.gz` | Explicit public source inventory, proofs, build pins, test harnesses, guides and evidence snapshot | Follow [setup](setup.md) in the extracted directory. |
| `-linux-amd64.tar.gz` | Checked example binary, [isolated launcher](runtime.md), fixtures, toolchain notices, API reference and evidence snapshot | Run `python3 -I launch.py --demo` inside the extracted package. |

Both archives contain a versioned root, `manifest.json`, `LICENSE`, `NOTICE.md` and `evidence/index.md`. The runtime requires Python 3.10+ and Docker with Linux amd64 support. It uses a digest-pinned Alpine image. No local Rattle installation, compiler image or npm dependencies are needed for the prebuilt demo.

## Verify and run the prebuilt demo

Download both named `.tar.gz` assets and `SHA256SUMS` from the same release. The automatically generated GitHub source snapshots omit the packaged evidence. Check the digest through a trusted channel before opening an archive. A checksum beside a file detects changes only when the expected digest itself is trustworthy. Run in a fresh directory containing those three files.

```sh
# macOS
shasum -a 256 -c SHA256SUMS
# Linux or Windows inside WSL 2
sha256sum -c SHA256SUMS
```

Use the command for your operating system. Both files should pass. Then run the following in the same directory.

```sh
tar -xzf prism-mcp-rattle-0.1.0-preview.23-linux-amd64.tar.gz
cd prism-mcp-rattle-0.1.0-preview.23-linux-amd64
python3 -I launch.py --check
python3 -I launch.py --demo
```

The offline check verifies listed payload hashes and matches the binary to both embedded reports. The demo runs six stock exchanges and closes stdin. Use [the packaged walkthrough](runtime.md) for a direct call, limitations and rollback. For a controller, set the extracted directory as its working directory and use `python3` with arguments `-I` and `launch.py`. Use a client that supports the pinned revision. The server speaks stdio only. The [developer kit](developer-experience.md#build-a-local-app) and [Rattle client tutorial](client.md) run from the source archive. The default launcher exposes the stock server.

## Build the archives from source

Run from the source root with the [Docker setup](setup.md) and Node.js 22+ with npm. For a clean run, use these commands in order. Full stock and peer verification each take time. A matching pair of reports in `build/` can be reused when only documentation or packaging code changes.

```sh
npm --prefix tools/schema ci --ignore-scripts --no-audit --no-fund
npm --prefix tools/schema test
python3 tools/test_tools.py
python3 tools/test_kit.py
python3 tools/onboarding.py --with-peer
python3 tools/test_preview.py
python3 tools/test_stability.py
python3 tools/stability.py
python3 tools/verify.py
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
npm --prefix tools/peer test
python3 tools/api_docs.py
python3 tools/preview.py
python3 tools/preview.py --check
```

The [packager](../tools/preview.py) writes to `build/preview/0.1.0-preview.23/`. It checks live report fields and hashes, rebuilds in the pinned compiler container, compares executable bytes by digest and tests the binary in the restricted runtime. It includes a fixed set of public paths, normalizes archive metadata, verifies the staged output and renames the completed directory into place. Files outside the allowlist stay out, including local settings, installed packages, caches and Git history. The source snapshot uses a canonical map of relative paths to SHA-256 digests and needs no Git commit.

`--check` compares both archives and checksums with the live checkout and reports offline. It never extracts files to disk. Repeating a build accepts an identical destination. If it differs, use a fresh directory with `--output PATH` for both commands. Keep each version separate. Compare hashes under the same Python, compression library, compiler, schema and Node pins. Do not assume different host tool versions emit byte-identical gzip streams or reports.

After extraction run the [client and server conformance checks](conformance.md) on the packaged SDK. Their reports are separate from the archives.

## What reviewers should inspect

- `evidence/index.md` names each check and its limits. `verification.json` and `peer.json` retain separate executable checks and bidirectional SDK observations. `api.html` is an offline API reference.
- `evidence/source.json` identifies the source snapshot. `dependencies.json` records toolchain and runtime pins plus locked development packages. The [notices](../NOTICE.md) describe the upstream MCP licensing record and Rattle notice tree.
- The proof covers the decoded stock decision. The executable also contains test modes. Use the launcher to select the stock server. A matching hash shows that the packaged executable is the one tested.
- Rehearse an install and rollback in fresh directories. Verify the [release gates](operations.md#ci-and-release-controls) before any distribution. The candidate contains no deployable HTTP service, production credentials or signed provenance.
