# Test both directions with the official TypeScript SDK

The optional stdio suite pins [the official TypeScript SDK](https://github.com/modelcontextprotocol/typescript-sdk) packages `@modelcontextprotocol/client` and `@modelcontextprotocol/server` to **2.6.0** for MCP **2026-07-28**. The two stock policies are synthetic fixtures. The SDK supplies the TypeScript protocol implementations and transports. The [test dependencies](../tools/peer/package.json) include TypeScript 7.1.2 and Node declarations 26.6.12. The compiler runs only when building the peer fixtures.

The [legacy checks](compatibility.md#run-the-checks) use the same locked SDK in separate client and server processes pinned to MCP 2025-11-25. They cover initialization, listing and a tool call. They do not contribute to the modern peer report.

## Run the check

Start with [Docker setup](setup.md) and a working `python3 tools/verify.py --example`. Use Node.js 22+ and npm in the same shell as Docker and Python. Use WSL 2 on Windows. From the public project root run the following.

```sh
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
npm --prefix tools/peer test
```

When Docker uses a non-default local socket, export its `unix:///` address in `DOCKER_HOST` in the same shell. The TypeScript stdio tests forward that override to the source builder and the interaction and legacy launchers.

The suite compiles the fixtures and starts four fresh pairs in sequence. Each pair builds the same Rattle executable inside an isolated Linux container. Allow several minutes. A passing run includes these lines.

```text
direct: 7 calls, 3 handler entries, clean exit
discovery-first: 7 calls, 3 handler entries, clean exit
Rattle client direct: 3 handler entries, clean exit
Rattle client discovery-first: 3 handler entries, clean exit
TypeScript client and server 2.6.0 passed both stdio modes for 2026-07-28. Wrote build/peer.json.
```

The ordinary [Rattle client tutorial](client.md) and proof checks run without Node.js. For interactive server testing, `python3 tools/serve.py --peer` exposes both stock tools and the [primitive demo](primitives.md) with handler markers on stderr. The default launcher exposes only `stock.lookup`.

## Check interactions against a packaged server

After installing the pinned peer dependencies, [verify and extract the Linux runtime](preview.md#verify-and-run-the-prebuilt-demo). From the source root, supply its trusted directory to the separate [interaction fixture](../tools/peer/interaction.mjs).

```sh
node tools/peer/interaction.mjs /path/to/prism-mcp-rattle-0.1.0-preview.23-linux-amd64
```

This uses the official client with the packaged `--interactions` server. It checks three distinct tool request IDs, a synthetic form and URL acceptance, one handler entry, a narrowed filter and graceful closure. It never navigates to a URL. Never use these automatic decisions with a live server. This optional smoke test runs separately from `build/peer.json` and covers one direction.

## HTTP peers

Follow the [loopback walkthrough](remote.md#check-both-official-peers) to exercise interaction requests from the official client and progress cancellation on the official server. HTTP checks produce `build/remote-evidence.json` separately.

## Tasks client interoperability

Run `python -m tools.task_peer` to test the optional Python [TaskClient](compatibility.md#poll-a-task) against the official [TypeScript Tasks server extension](https://github.com/modelcontextprotocol/typescript-sdk/blob/main/docs/servers/tasks.md). This test needs Python 3.11+, Node.js 22+ and npm. It uses no Rattle executable or Docker. From the source root on macOS, Linux or WSL 2, run the following.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r tools/remote/requirements.txt
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
python -m tools.task_peer
```

The [runner](../tools/task_peer.py) opens an ephemeral loopback HTTPS connection to a [Node fixture](../tools/peer/task-server.mjs). SDK 2.6.0 supplies `McpServer`, `TasksExtension` and `InMemoryTaskStore`. The fixture maps two short-lived test credentials to separate principals sharing one store. It checks revision, method and name headers. The TypeScript SDK handles creation, polling, input updates and cancellation. The Prism SQLite host is absent from this path.

| Preview.23 check | Observed outcome |
| --- | --- |
| Per-request negotiation | Discovery advertises Tasks. Omitting the extension yields an ordinary result for an optional tool and `-32021` for a required one. |
| Deferred completion | Declaring the extension on the same optional tool returns a handle. Polling retrieves the inline result. |
| Access isolation | A second principal gets the same `-32602` error as an unknown ID on get, update and cancel. |
| Partial answers and resume | A new client with the original identity sees only the second open question. Resubmitting a stale decline cannot reverse an accepted answer. |
| Tool failure | `completed` carries `isError: true`. |
| Protocol failure | `failed` carries the original JSON-RPC error. |
| Local poll limit | Two reads exhaust the budget. The job remains `working`. |
| Cancellation | A second cancellation succeeds. The server sees one abort and ignores a late completion. |

All eight checks passed. The server observed five task creations and one completed two-form review. `build/task-client-peer.json` records checks, peer counters, source hashes and pins. It omits credentials, answers and task IDs. Treat it as a separate interoperability report. Neither the [core scores](conformance.md) nor the [44 optional server checks](conformance.md#optional-tasks) include these checks.

The extension is experimental. This fixture uses synthetic form decisions and a single live server process. The separate [SQLite recovery drill](compatibility.md#recovery-and-expiry) exercises host restarts. This peer excludes task notifications, OAuth negotiation, distributed state and a native Rattle Tasks client. The client never connects to an arbitrary user-supplied server in this test.

## What the two connections check

Each direction runs a direct connection and a discovery-first connection. All four check request order, revision metadata, synthetic argument values, results and actual handler entries. The fixtures reject extra sends and legacy fallback.

| Direction | Direct | Discovery-first |
| --- | --- | --- |
| [TypeScript client](../tools/peer/peer.mts) → [Rattle server](../src/server_demo.rt) | An explicit modern prior supplies revision and capability. The first request is `tools/call`. | An observed `StdioClientTransport` probes in place. Check discovery metadata, identity, zero TTL, names and both schemas before sending calls. |
| [Rattle client](../src/client_demo.rt) → [TypeScript server](../tools/peer/server.mts) | Compile two handler-free contracts from local schema strings. No tool discovery or tool listing. | Check `server/discover`, compile the definitions from `tools/list` and select by exact name. The server deliberately lists the two tools in reverse order. |

The TypeScript server uses the low-level `Server` with [the SDK stdio serving entry](https://github.com/modelcontextprotocol/typescript-sdk/blob/main/packages/server/src/server/stdio.ts), `serveStdio`, configured to reject legacy openings. The SDK handles discovery, protocol selection and response encoding. The test transport observes messages before dispatch. Handler functions record their own entries. The two peers run on exclusive pipes. The host closes its duplicate handles, bounds the session and waits for both processes.

## Distinguish correct output from correct dispatch

Both tools use identical schemas. The calls below distinguish their grants and handler behavior. Each session attempts the same seven operations.

| Tool | SKU | TypeScript client → Rattle | Rattle client → TypeScript | Handler |
| --- | --- | --- | --- | --- |
| `stock.lookup` | `"A17"` | 7 units | 7 units | `stock.lookup` |
| `stock.reserved` | `"A17"` | 2 units | 2 units | `stock.reserved` |
| `stock.reserved` | `"B42"` | 1 unit | 1 unit | `stock.reserved` |
| `stock.lookup` | `"B42"` | `-32602` | `-32602` | None |
| `stock.reserved` | `"A18"` | `-32602` | `-32602` | None |
| `stock.lookup` | `17` | Corrective tool error | Local input rejection | None |
| `stock.reserved` | `17` | Corrective tool error | Local input rejection | None |

Each discovery-first session must send `server/discover` followed by exactly two `tools/list` requests. Both servers return one tool per page. The official client aggregates the pages. The Rattle client follows `Reply::Page` explicitly. The three successful entries occur at attempts 1–3 in direct mode and 4–6 after discovery and listing. The TypeScript client also checks text and structured content together. The Rattle client validates structured output against the original contract. The [raw-frame tests](../tools/server_cases.py) independently drive all seven calls into the Rattle server.

## Additional synchronous operations

The printed totals above refer to stock calls and stock handler entries. Each of the four sessions also sends eleven [resource, prompt and completion requests](primitives.md). The transport observers record these separately as `primitives`. The `handled` array records five additional entries. Lists never enter application handlers.

| Requests in order | Expected result |
| --- | --- |
| Resources and templates | One guide, one stock template and no hidden resource |
| Three reads | Text guide, base64 stock value and denial for `B42` |
| Prompt list and two prompt requests | Required `sku`, five typed messages and a missing-argument rejection |
| Three completions | Prompt and template suggest `A17`. The hidden prompt is rejected. |

Both clients validate the values and the three `-32602` errors. The peer comparison requires the exact operation order and the handler sequence `read, read, prompt, completion, completion`. Image and audio bytes test transport only.

## Regression cases

- **Numeric SKU.** One call with `{"sku":17}` is enough to show the difference. The TypeScript client sends it and receives `isError`. The Rattle client returns `Error::Input` without sending. The comparison requires exactly those two local rejections and no handler entries for either invalid attempt. Forwarding either invalid call or accepting any other discrepancy fails the suite.
- **Modern response selection.** With this pinned SDK, directly attaching `Server.connect` to the bare transport produced `-32601` for discovery and omitted `resultType` on successful calls. Using `serveStdio` selects the modern encoder. The first direct call and the first discovery request exercise both paths. The [protocol probes](../tools/protocol_cases.py) also reject a missing result tag. Keep strict client validation when upgrading the SDK.

## Evidence and limits

The [runner](../tools/peer_checks.py) removes stale evidence before compilation. It checks both directions against each other and against independent fixture expectations, so identical mistakes still fail. A successful run atomically writes `build/peer.json`. Its `result.sessions` records TypeScript client runs and `result.reverse` records Rattle client runs. Each contains the mode, actual request targets, typed outcome summaries, handler markers and executable hash. The report includes dependency and input digests. Raw messages, argument values and peer error text stay out of the report.

Run `python3 tools/verify.py` and regenerate `python3 tools/api_docs.py` to bind the peer status to the current executable and evidence. After changing either SDK pin, repeat the locked install and peer test. After Rattle changes, rerun both suites. On failure check Docker startup and the first failed mode before generating new evidence.

The result covers this synchronous stdio profile on one host. It does not establish full conformance, HTTP support or independent build reproduction. Only the decoded stock decision has [proof evidence](verification.md). The TypeScript stock handlers, second policy, transports and client driver have executable tests.
