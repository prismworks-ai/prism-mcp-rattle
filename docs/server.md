# Run the stock server

The default example serves `server/discover`, `tools/list` and `tools/call` for MCP 2026-07-28 over [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio). By default one host principal has access to one synthetic tool, `stock.lookup`. The optional [peer test](peer.md) adds `stock.reserved` and the [resource, prompt and completion service](primitives.md) with `python3 tools/serve.py --peer`. No credentials or inventory service are involved.

Use `Driver::with_service` for additional operations or a server without tools. Use `Driver::with_content` to supply a tool output renderer. Both use the same event loop, worker, cancellation, deadline and queue limits. The examples below use the default stock configuration.

## Make a direct call

Complete the [Docker setup](setup.md), then run this command at the repository root on macOS, Linux or inside WSL 2.

```sh
python3 tools/serve.py <<'MCP'
{"jsonrpc":"2.0","id":"3","method":"tools/call","params":{"name":"stock.lookup","arguments":{"sku":"A17"},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}
MCP
```

Expect the string ID `"3"`, a complete result, text content and `"structuredContent":{"units":7}`. Replace `"A17"` with the number `17` to get a corrective tool error. A different well-formed SKU has no host grant and returns `-32602`. Self-reported client information cannot change the principal.

[The launcher](../tools/serve.py) builds with the pinned compiler on each launch. Allow time for the image pull and compilation before waiting for the first reply. It streams a fixed-length source archive into the isolated Linux container, then relays stdin to `--stdio`. Compiler diagnostics and the executable hash go to stderr. Reserve stdout for JSON. Avoid merging those streams.

For an interactive run, start `python3 tools/serve.py` and send one compact JSON object per line. Try discovery and listing first.

```jsonl
{"jsonrpc":"2.0","id":1,"method":"server/discover","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{},"io.modelcontextprotocol/clientInfo":{"name":"example-client","version":"0.1.0"}}}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{},"io.modelcontextprotocol/clientInfo":{"name":"example-client","version":"0.1.0"}}}}
```

Use the call above next. End with a newline and close stdin with Ctrl+D on an empty line. Each message carries its own metadata. The modern driver skips legacy initialization. Use the separate [legacy stdio adapter](compatibility.md#connect-a-legacy-peer) for older tools clients. [The fixtures](examples/stock.json) contain expected replies. Send only each `request` object and keep fixture policy flags off the wire.

## Enable interactions

Install [an interaction gate or subscription policy](interactions.md) on a fresh driver. The stock launcher keeps both disabled. On a custom transport flush `end_subscriptions()` before graceful shutdown. Use `shutdown()` directly after transport failure.

## Embed the driver

[The executable example](../src/server_demo.rt) supplies all settings and handler functions. [Driver](../src/server.rt) borrows one [frozen catalog](catalog.md) for its lifetime. The server's `visible` callback returns a `View` with a public description and a safe input correction, or `None`. The same callback governs listing and calls before field validation. The separate catalog policy authorizes the exact validated input. Keep both callbacks quick and local.

```rust
let mut driver = Driver::new(&catalog, settings(false)).unwrap();
assert!(driver.receive(CALL).unwrap().is_none());
let reply = driver.step().unwrap().unwrap();
```

1. Send one unframed message to `receive`. Forward any immediate message it returns, including progress. Silence can mean a notification or queued work.
2. Call `step` until it returns `Ok(None)`. Each step runs one admitted call synchronously. Feed cancellations before stepping to discard queued work. An in-memory caller cannot feed new messages while `step` holds the driver.
3. Call `shutdown` to discard the queue. On a fatal `Err(())` close the transport. For stdio, give a fresh driver to `serve_stdio` instead of stepping it manually. This consumes the driver and owns process stdin and stdout. Exit the process on transport failure.

**Migration from P2.1.** Construct standalone contexts with `Context::new(tenant, subject, attempt, deadline)`. Struct literals no longer work because server contexts carry a private stop signal. Standalone contexts retain caller-supplied ticks and no signal. For server calls the deadline and policy expiry use milliseconds since driver creation. Return `Some(call.context.deadline)` only after independent authorization if the grant lasts for the full call. Attempt numbers are local to one driver. Use host operation IDs for durable deduplication.

## Lifecycle and limits

| Event | Driver behavior |
| --- | --- |
| Discovery and listing | The default example advertises tools only. Sort visible definitions by name and emit both compiled schema sources. The [paging policy](pagination.md) defaults to 64 entries per page and private hints with zero TTL. The peer demo uses one entry per page. |
| Admission | Up to eight queued and running calls combined. One worker runs handlers in order. A full queue returns `-32000`. Other replies can overtake running calls. Match IDs by type. Duplicate active IDs receive an uncorrelated invalid-request error. |
| [Progress](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/progress) | An admitted call with `params._meta.progressToken` gets one `notifications/progress` message with progress 1. Active tokens must be unique. No token means no progress notification. |
| [Cancellation](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/cancellation) | Send `{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":"3"}}` while that string ID is pending. Queued work is dropped. A running handler sees `context.cancelled()` and its late reply is suppressed. Unknown, malformed or late notifications receive no reply. |
| Deadline | The demo gives calls 30 seconds from driver receipt, including queue time. Progress cannot extend it. Expiry produces `-32000` and suppresses late completion. A running call holds its slot until the worker returns. |
| Failure | Invalid visible arguments and reported handler failures return `isError: true`. Invalid output is withheld and yields `-32603`. Unknown, hidden and denied tools share the same error. Effects may already have occurred after entry. |
| Framing | The [adapter](../src/stdio.rt) reads bounded chunks, accepts LF or CRLF and writes one flushed JSON line per message. The [codec limits](wire-decisions.md) apply. Frames and replies are capped at 1 MiB. Fatal input or output errors stop admission. |
| Shutdown | A clean EOF drains accepted work, then joins the worker. A partial final line fails even when it contains valid JSON. Explicit in-memory shutdown discards pending work. |

Cancellation is cooperative. Poll `context.cancelled()` between bounded units of work and before effects. There is no forced interruption, rollback or automatic retry. A blocked host callback, stuck handler or peer that stops reading stdout can delay shutdown. Apply an external process timeout for evaluation. The preview has no HTTP adapter, durable attempt store, peer certification or driver theorem.

## Verify handler entry

Run `python3 tools/verify.py --example`. [The process harness](../tools/server_cases.py) launches fresh servers, checks all seven fixtures and seven two-tool cases and compares test-only stderr markers against expected entry counts separately from stdout. It also exercises the plain launcher mode, hidden listing, input substitution, progress, timeout, cancellation after observed entry, silent notifications, truncated EOF and a blocked output pipe. The [official TypeScript peer test](peer.md) runs separately. The complete [verification run](verification.md) adds the compiler rejection and stock proof checks.
