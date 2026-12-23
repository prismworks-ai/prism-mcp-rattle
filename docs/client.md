# Use the Rattle client

For the separate HTTP test profile, see [client conformance](conformance.md#run-the-client-scenarios). Its synthetic authorization host and automatic form answers are for local testing only.

The client supports MCP `2026-07-28` with a direct contract or a discovered definition. The [compatibility guide](compatibility.md) covers `Reply::Extension`, discovery requirements and explicit legacy sessions. From the source root after [Docker setup](setup.md), run the following on macOS, Linux or Windows under WSL 2.

```sh
python3 tools/client.py
```

The [supervisor](../tools/client_cases.py) compiles once and connects two Rattle processes inside the isolated Linux container. It also runs cancellation, timeout, peer EOF and forced shutdown cases. A successful run prints these lines.

```text
stock.lookup(A17) = 7, stock.reserved(B42) = 1, stock.lookup(B42) denied
Rattle client passed 6 supervised scenarios
```

## Request resources, prompts and completions

Use `Client::request` with a typed `Operation` and match `Reply::Answer` against the originating ID. See [the complete guide](primitives.md) for all six operations and content limits. The supervised tutorial includes eleven additional requests covering positive and denied outcomes.

## Make a call

In the [executable tutorial](../src/client_demo.rt), `Client::stdio()` owns the connected pipes. `Contract::compile("stock.lookup", INPUT, Some(OUTPUT))` uses the two [schema strings](../src/catalog_demo.rt) without a handler. Its caller passes both the client and contract into `tutorial`. This excerpt sends a typed record, expects an admission update from this particular server and checks the final structured value.

```rust
let input = vec![("sku".to_string(), Scalar::Text("A17".to_string()))];
let id = client.call(tool, &input, 5000, true).unwrap();
assert!(matches!(reply(client, id), Ok(Reply::Progress(_, _, _))));
units(reply(client, id).unwrap(), 7);
```

For your own session, match `client.next_event()` until the IDs you submitted reach terminal outcomes. The example uses assertions and a helper that expects one pending ID. A general client must handle zero or more progress messages and out-of-order responses. Keep diagnostics on stderr.

1. For direct access, pin the name and schemas locally. To discover tools, await `Reply::Discovered` or `Reply::Capabilities` with `tools` enabled from `discover`, then `Reply::Tools` or `Reply::Page` from `list`. The first checks the revision and tools capability. The second compiles each page before exposing it. Each request carries its own metadata.
2. Select a tool by exact name and review `schemas()` against local expectations before sharing data. A peer definition cannot authorize a call. The example chooses `stock.reserved` explicitly. Do not use the first result or match by schema alone.
3. Pass a `Record` to `call` or a JSON object string to `call_json`. Both paths use the [Draft 2020-12 validator](json-schema.md). Invalid arguments fail locally before any request goes on the wire. Typed fields support nested records, arrays, null and exact numeric tokens. There is no generated struct per tool.
4. Save the returned ID. An event's `result` is scoped to that ID. A separate error from the event pump ends the connection. Call `close()` in either case, reconcile outstanding IDs and exit the stdio process.

## Handle interactions

[Enable elicitation and subscriptions](interactions.md) explicitly. The sixth supervised scenario uses synthetic decisions, two input rounds and a graceful stream close. It never navigates to a URL.

## Interpret outcomes

| Observation | Meaning and action |
| --- | --- |
| `Busy`, `Input` or local `Schema` | No call submitted. Respect the eight-request limit or correct the input or contract. |
| `Input` | Await a user decision for each key. Use `respond` once and track the fresh ID, or cancel locally. |
| `Listening` and `Changed` | Check the acknowledged subset and route updates by ID. The subscription remains pending. |
| `Ended` | The server closed the subscription. Resume only by explicitly listening again. |
| `Progress` | Match the requested token. Only finite increasing values for a live request are delivered. Progress never moves its deadline. |
| `Page(items, next)` | Keep the typed items and pass `next` to [`fetch`](pagination.md). The final page uses the usual `Tools` or `Answer` variant. |
| `Stale` | Discard the interrupted walk. Refresh under the current policy. |
| `Answer` | Typed list, resource contents, prompt messages or completion suggestions for the originating request. |
| `Content` or `ContentError` | Rich or annotated blocks. `Content` may also include structured data. Only a supplied output schema establishes a schema check. |
| `Output` | The structured record passed the specific plan retained at submission. The server's companion text is discarded. |
| `Value` | A validated non-object result, including arrays or null. Handle this additional `Reply` variant when matching exhaustively. |
| `Text` | No output contract was supplied. Treat the text as untrusted data. |
| `ToolError` | The peer returned `isError`. Inspect its text as data. Handler execution remains unknown. |
| `Protocol(code)` | A JSON-RPC error, including authorization denials the peer presents as invalid parameters. The client discards the peer message and data. |
| `Output(rule)` error, `Malformed`, `Unsupported` or remote `Schema` | Reject the result. A failed output check can follow an effect. Never execute instructions embedded in a response. |
| `Timeout` or successful `cancel(id)` | The ID is retired locally. Delivery of cancellation and remote rollback are never guaranteed. |
| `Transport` or fatal receive error | Close, inspect the returned outstanding IDs and reconcile possible effects before any retry. `Closed` also signals a method used on the wrong transport. |

## Transport and lifetime

Use **one stdio client per process**. The host must provide exclusive pipes and supervise process lifetime. The pinned standard library lacks a child-process launcher. The tutorial uses private FIFOs, fixed arguments, separate diagnostics, watchdogs and explicit waits. The client has independent reader and writer workers so a blocked peer cannot stall deadline polling. Closing waits up to 500 ms for writer drain. A blocked read can survive close until EOF or process exit. Start a fresh process for the next session.

For a custom transport, use `Client::new()` as in [the tests](../src/client_tests.rt). Drain `take_frame()` in order, adding a newline for stdio. Deliver each bounded response to `receive`. Poll `expire()` until it returns `None` between reads, including during idle periods. Drain again after cancellation or expiry. Taking a frame transfers delivery responsibility to the host. On shutdown, cancel and flush explicitly before `close` if needed. Closing discards remaining in-memory writes.

The driver accepts eight pending requests, 16 outbound frames and eight buffered inbound stdio events. Each message has a 1 MiB limit. Timeouts span 1 ms through 24 hours. A full stdio write queue fails the connection. Positive numeric IDs increase through the JSON safe integer range and never wrap or repeat in a session. Wrong-type IDs, duplicates, retired IDs and unrelated progress do not resolve other requests. There is no automatic retry.

Use [`Client::fetch`](pagination.md) for private cache reuse and pagination. Each list page holds up to 64 entries. Only the three documented interaction methods accept multi-round replies. Unsupported schemas fail closed. There is no legacy initialization, automatic negotiation, HTTP or reverse request handler. The [verification record](verification.md) distinguishes local process tests from the [TypeScript SDK tests](peer.md). The latter also run this client against a pinned SDK server using direct contracts and a reversed tool listing.
