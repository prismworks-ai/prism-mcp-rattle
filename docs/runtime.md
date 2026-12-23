# Prism MCP Rattle 0.1.0-preview.16

The default server runs the modern stock profile with a 384 MiB container limit. To try the optional compatibility profiles, use the matching source package and follow docs/compatibility.md there. The optional `python3 -I launch.py --interactions` profile is for the source package’s `tools/peer/interaction.mjs` test only. Its synthetic host simulates external approval without contacting a browser or identity service.

**Research preview for Linux amd64.** Use synthetic data only. Verify the archive against a trusted checksum before extraction. These files are unsigned. Read `NOTICE.md` before use. The original SDK is licensed under Apache-2.0. There is no production support.

## Try the packaged server

Use Python 3.10+ and Docker with Linux amd64 support. On Windows run these commands inside WSL 2. On Apple Silicon enable compatible x86-64 translation. No compiler or npm install is required. The first run may pull the pinned Alpine image.

From this extracted directory run the following.

```sh
python3 -I launch.py --check
python3 -I launch.py --demo
```

The first command checks local file digests offline and matches the executable to the proof report and all four peer sessions. The second replays six requests over the actual stdio transport. It checks discovery, listing, a successful call, invalid arguments, an unknown tool and an unsupported revision.

To make your own call, run this example.

```sh
python3 -I launch.py <<'MCP'
{"jsonrpc":"2.0","id":"3","method":"tools/call","params":{"name":"stock.lookup","arguments":{"sku":"A17"},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}
MCP
```

Expect `"structuredContent":{"units":7}`. Replace `"A17"` with the number `17` to receive a corrective tool error. The server reads one JSON object per line and drains accepted work on EOF. For an interactive session start `python3 -I launch.py` and finish with Ctrl+D on an empty line.

## Boundaries

The launcher sends the checked binary into a temporary filesystem, confirms the digest again and selects only `--stdio`. The process runs as UID 1000 with a read-only root, no network, no host mounts, dropped capabilities and bounded memory, CPU and process count. Use this launcher for evaluation. The raw example executable also contains test and diagnostic modes.

The demo principal has one approved stock lookup. This is a tools-only MCP 2026-07-28 profile with a closed stock schema, a bounded Draft 2020-12 evaluator, one worker, eight pending calls, a 1 MiB frame limit and cooperative cancellation. The stock decision has a narrow proof over decoded inputs. The transport, driver and schema validator have executable tests. The compiler is a research preview with known soundness gaps. Use a supervisor timeout for blocked hosts or unresponsive peers.

Open `evidence/index.md` for scope, `evidence/api.html` for the API and `manifest.json` for payload hashes. Keep versions in separate directories. To roll back, close stdin, wait for exit and start the previously checked directory. The demo has no persistent store.
