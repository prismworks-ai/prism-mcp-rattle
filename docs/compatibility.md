# Optional compatibility

Start with the modern driver. Add only the profile your peer needs. The default stock server advertises none of these features. A peer cannot activate them by sending capabilities. Use synthetic data for this preview.

| Need | Enable | Boundary |
| --- | --- | --- |
| Namespaced queries | Rattle `with_extensions` on each role | Pure synchronous object queries, MCP 2026-07-28 |
| Roots, sampling or logging | Rattle `with_deprecated` per feature | Explicit input decisions and bounded log delivery |
| Deferred tools | Python `Tasks` and `TaskClient` with the [protected loopback host](remote.md) | SQLite, one owner, polling |
| Older tools peer | Separate Python [stdio adapter](../tools/compat/legacy.py) | MCP 2025-11-25, serial sessions |

## Run the checks

Verify and extract [both preview archives](preview.md) side by side. From the source directory use Python 3.11+ and [Linux amd64 Docker](setup.md) on macOS, Linux or inside WSL 2. Run the native examples and the two host test modules without installing optional packages.

```sh
runtime="../prism-mcp-rattle-0.1.0-preview.16-linux-amd64"
python3 -m unittest tools.compat.test_legacy tools.compat.test_tasks
python3 -m tools.compat "$runtime"
```

For the protected example add the HTTP dependencies. For the official legacy clients and servers add the [peer prerequisites](peer.md). Use either flag separately for a focused run. Together they run the full compatibility suite and write `build/compat-evidence.json` with source hashes, pins, binary digest and outcomes.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r tools/remote/requirements.txt
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
python -m tools.compat "$runtime" --tasks --peer
```

## Register a query

Follow [the labels provider and round trip](../src/extension_tests.rt). Define a [Descriptor](../src/extensions.rt) with an owned reverse DNS prefix, extension name, protocol, revision, dependencies and routes. Each route declares a policy action, object schemas, a byte limit, example pair and authorization callback. The server requires a handler. Keep callbacks pure, fast and nonblocking. They execute synchronously in the driver. Registration trusts linked code and provides no sandbox.

```rust
let registry = Registry::freeze(vec![labels()]).unwrap();
let mut driver = driver.with_extensions(registry).unwrap();
```

Freeze before traffic. Limits are 16 descriptors, four methods per descriptor and 64 KiB per payload. Duplicate IDs, reserved namespaces, methods outside the namespace, missing dependencies, cycles and invalid examples fail startup. Use a separate registry with `Client::with_extensions`. Discover before `Client::extension` and rediscover after invalidation. The client matches settings and dependencies and sends the negotiated settings on each call.

The example uses `org.example/labels/read` with revision `1`. Pass `{"key":"public"}` as the input. The driver validates parameters excluding `_meta` and authorizes the operation before invoking the handler. Both roles check `result.value`. `Reply::Extension` contains the validated JSON string. Unknown routes return `-32601`, missing negotiated support returns `-32021` and the private key is rejected with `-32602`. Unknown advertised extensions stay inert. The query envelope belongs to this provider. Other extensions can define different envelopes.

## Review deprecated input

For the [interaction](interactions.md) example, configure the review handler first. `Driver::with_deprecated(true, true, true)` enables roots, sampling and logging respectively. The corresponding client settings are `Client::with_deprecated(true, true, Some("info"))`. Turn off unused booleans and pass `None` for no logs. Update exhaustive matches on `Challenge`, `Decision` and `Reply` when upgrading.

- Inspect `Challenge::Roots` before supplying `Decision::Roots`. At most 16 distinct local `file:///` URIs are accepted. The decoder checks an optional display name and discards it. A root grants no file access.
- Review `Challenge::Sample` as untrusted text with a requested token budget. The profile handles a single text prompt up to 1024 requested tokens. A host may supply `Decision::Sample` with model and text. The decoder checks and discards an optional `stopReason`. Both optional strings must be nonempty and at most 4,096 bytes. No automatic model invocation.
- The example can emit an informational admission notice when no progress token is present. `Client::drain_logs` returns at most eight buffered messages, each at most 4096 bytes. Do not forward peer data to telemetry without review.

## Defer a tool

The [executable walkthrough](../tools/compat/__main__.py) defines `durable`. The [Tasks host](../tools/compat/tasks.py) owns scheduling and the [store](../tools/compat/store.py) owns transitions. Rattle still checks the tool at execution. The native query registry cannot register the reserved Tasks namespace.

1. Create a private directory on local storage. Use a separate database per issuer, resource and subject. Pass `Tasks(Store(path), subject, ["stock.lookup"], allow, confirm=True)` to `serve(pool, tls=..., policy=..., tasks=tasks)`. Bind the authenticated subject to the worker principal. Authorize creation, execution and each task method independently. Apply equivalent policy to ordinary synchronous calls, which remain available.
2. Use `TaskClient(remote).request` for explicit operations. Check discovery. Only requests advertising `io.modelcontextprotocol/tasks` with empty settings are eligible. The host chooses configured tools. Save a returned `taskId` under the caller identity. A committed creation returns `working`. Never retry a call automatically after a lost response.
3. Schedule `await tasks.run(key, factory)` once per queued generation. The factory supplies a fresh matching Rattle worker. Confirmation pauses before execution. Poll `tasks/get` no faster than `pollIntervalMs`. Present the original operation and the pending question to the user. For `tasks/update` send the requested field ID and an explicit accept with boolean `confirm`, decline or cancel. Only a positive answer queues execution. Schedule the next step explicitly. The example uses a synthetic approval.
4. Poll to a terminal state or call `tasks/cancel`. Mirror the task ID in `Mcp-Name` on get, update and cancel. A tool business error is a completed result. A protocol error is a failed task. Cancellation prevents late results from replacing the terminal state. It cannot undo external effects.

The store uses immediate SQLite transactions, generation checks, owner-only file permissions and a 64 KiB payload bound. Capacity defaults to 128 retained tasks, configurable up to 1024. Lifetime defaults to one minute, capped at 24 hours and the original credential expiry. Unknown, expired and foreign handles have the same public error. Expiry is enforced on access. Treat the database and backups as sensitive even after expiry. This example has no encryption layer, public listing, task notifications, generic input workflow or distributed scheduler.

**Recovery and rollback.** Reopen the same store and examine `pending(owner)`. Resume queued work only. A timeout or crash can leave a running claim with an unknown outcome. Establish what happened independently and use `reconcile` with the matching generation and result or error. Never replay that claim. Stop new submissions and drain or expire outstanding work on the compatible host before disabling Tasks. Retain the matching host, database format and policy for recovery. Keep a rollback copy separate from the live store.

## Connect a legacy peer

Configure the old client to launch this command from the extracted source directory. Use absolute paths in host configuration. Standard output carries protocol messages only.

```sh
python3 -m tools.compat "$runtime" --legacy-stdio
```

The adapter handles `initialize`, `notifications/initialized`, ping, `tools/list` and `tools/call`. It translates to an isolated modern worker with fresh metadata. EOF closes the session. For an outbound connection use `legacy.Client(factory)` and await `connect("2025-11-25")`. The default is pinned modern. Explicit `connect("auto")` probes discovery before any effect and starts a fresh process for legacy negotiation on bounded silence or an unrecognized probe error. Recognized modern errors stay modern. No replay of submitted calls. HTTP status classification is tested separately. Legacy HTTP transport is outside this preview.

## Revision and evidence

Review the [pins](../tools/compat/pins.json) independently on upgrades. Compare the [extension model](https://modelcontextprotocol.io/extensions/overview), [pinned Tasks contract](https://github.com/modelcontextprotocol/ext-tasks/blob/09781e83a0ff0367b7df591ceb21ad9562d0e229/specification/2026-07-28/tasks.md), [modern version selection](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) and [legacy lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). The [verification record](verification.md) separates local tests, interoperability and the stock proof. These profiles remain experimental.
