# Ask for input and follow changes

Use this opt-in profile when an operation needs a human decision or a client needs change notifications. It targets MCP `2026-07-28` in memory and over stdio. The stock server and generated stock app keep the interaction hooks disabled. See [optional input](compatibility.md#review-deprecated-input) before matching the new roots and sampling variants. Treat peer prompts as untrusted and exclude secrets from answers.

After [Docker setup](setup.md), run `python3 tools/client.py`. In the interaction scenario two Rattle processes exchange a form, an HTTPS challenge, a final tool result and a subscription acknowledgement and close. Expect `Rattle client passed 6 supervised scenarios`. The [test host](../src/interaction_tests.rt) uses synthetic decisions and never opens a browser. Use `python3 tools/verify.py --example` for adversarial cases and the blocked-reader test. The [packaged smoke test](peer.md#check-interactions-against-a-packaged-server) also exercises the official TypeScript client.

## Ask before scheduling work

On a fresh driver install a decision function with the signature `fn(&Context, &str, &str) -> Step`. It receives the trusted host context, method and original parameters encoded as a JSON object without metadata or retry fields. Treat its inputs as untrusted. Keep the hook fast, deterministic and free of effects.

```rust
let mut driver = driver.with_interactions(gate).unwrap();
```

1. The driver validates and authorizes `tools/call`, `resources/read` or `prompts/get`. It asks the gate before scheduling the handler. All other methods bypass this hook.
2. Return `Step::Ask` with named `Challenge::Form(message, schema_json)` or `Challenge::Url(message, url)` entries. Each local name must be a unique identifier across the operation. Empty `Ask` requests an explicit state-only retry. No permit survives between rounds.
3. On retry the driver consumes the opaque handle, checks the answers and runs admission again. `Context::round` counts successfully completed rounds, including valid state-only retries. `ctx.inputs` contains accepted answers paired with their local names. The gate can ask again, deny, or proceed. Decline and cancel stop before handler entry. A submitted false boolean is a valid form response. Check its meaning before proceeding.
4. Only `Step::Proceed` queues the newly authorized work. The ordinary worker still checks expiry, cancellation and outputs. A peer can fabricate any form answer. Independently enforce authorization and verify external completion against your own authenticated user and operation before proceeding.

See the [server gate and client examples](../src/interaction_tests.rt) and [single-use state implementation](../src/rounds.rt). A disabled gate rejects retry data. A required mode missing from client capabilities yields `-32021`. Unknown, changed, expired or reused state and rejected decisions return `-32602` without reflecting answers.

## Retry with a fresh request ID

Keep the original method, parameters, client identity and capabilities. Echo the latest `requestState` exactly. Use only the keys from the latest `inputRequests`. Treat a replacement challenge as a new decision. Never copy a previous approval into it.

| Input to an enabled gate | Server behavior |
| --- | --- |
| Valid handle and every requested answer | Validate each requested answer. Ignore unrelated keys. Recheck admission and consult the gate with the complete batch. |
| Valid handle with a missing key or no answers to a question | Consume the old handle and discard the incomplete batch. Retain prior completed rounds. The gate can issue another nonempty challenge with a fresh handle or reject. No handler entry. |
| Invalid answer, decline or cancel for a requested key | Reject the attempt even when another answer is missing. The consumed handle cannot be reused. |
| Answers without a handle | Discard all answers. A fresh request may receive a new challenge after admission. The answers cannot complete a call. |
| State-only challenge | Echo the handle with no answers. Extra answers to this kind of challenge are rejected. |

A retry consumes the same attempt, byte and time budgets even if nothing was accepted. An omitted handle cannot identify a previous operation. Its original challenge remains valid only until consumed, revoked or expired. See [the HTTP controls](conformance.md#input-retry-controls).

## Collect an explicit decision

Configure the client before its first request. The first argument enables form mode. The second enables URL mode only for the listed origins.

```rust
let mut client = client.with_elicitation(true, vec!["https://example.invalid".to_string()]).unwrap();
```

For `Reply::Input(items)`, associate the event ID with the original operation and pause. Show the trusted server identity and requested action. Present every question as untrusted text. Preserve the server's keys exactly. Offer decline and dismissal. The application supplies one `Decision` per key, then passes `Vec<(String, Decision)>` to the client.

```rust
let retry = client.respond(id, answers).unwrap();
```

Use the returned ID for the next event. A successful retry keeps the original output contract and deadline. Invalid local answers can be corrected before submission. For an empty item list, explicitly choose whether to retry with an empty answer vector. For deferral use bounded backoff within the remaining time. No automatic replay occurs. Calling `cancel` on a paused request drops it locally. Unused server handles expire or are cleared on invalidation or teardown.

| Challenge | Host action |
| --- | --- |
| Form | Display editable fields and let the user review the final values. Use `Decision::Submit(record)` only after approval. Do not collect credentials, payment secrets or tokens. |
| URL | Show the complete URL and highlight the host. Require user consent before opening it in an external browser isolated from the client and model. Report `Decision::Opened` without content. The SDK performs no navigation, fetching or confirmation of external identity. |
| Either | Use `Decision::Decline` for refusal or `Decision::Cancel` for dismissal. Never substitute a default answer. |

The [form codec](../src/interactions.rt) accepts up to 32 top-level fields, primitive strings, numbers, integers, booleans and string selections including multi-select enums. It checks declared fields and required values against the [bounded schema evaluator](json-schema.md). Nested data, undeclared submitted keys and legacy `enumNames` are outside this profile. Treat formats and defaults as annotations. The host owns field labeling, privacy review and semantic validation.

The URL profile uses exact lowercase ASCII HTTPS host origins, with no trailing slash on configured origins, wildcards, credentials, explicit ports or Punycode. Up to 32 origins are allowed. Never put secrets, private user data or pre-authenticated links in the URL. The host must enforce its own redirect policy. See [MCP elicitation](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation) and [multi-round requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr).

## Subscribe and reconnect

Install `with_subscriptions` on a fresh server. The first argument is a host policy `fn(&Context, &Change) -> bool` checked at acknowledgement and publication. The second is an optional nonblocking stdio source `fn() -> Option<Broadcast>`. Use `None` for a custom transport and call `publish` directly.

```rust
let mut driver = driver.with_subscriptions(allow, None).unwrap();
let mut client = Client::new();
```

After discovery and after checking the peer offers tool list updates, open the stream.

```rust
let id = client.listen(vec![Change::Tools], 5000).unwrap();
```

- Check discovery flags in `Reply::Capabilities` for tool, prompt and resource list changes and individual resource updates. The client can request a subset with `Change::Tools`, `Prompts`, `Resources` and `Resource(uri)`. A read grant is required for each exact URI.
- Route `Reply::Listening(accepted)` by the opening ID. Check the accepted subset, which may be empty. Only matching events after acknowledgement yield `Reply::Changed` and [cache invalidation](pagination.md). Wrong-type and unknown IDs are ignored. A malformed acknowledgement or out-of-filter delivery fails the stream.
- On a custom transport deliver each frame returned by `driver.publish(change)` immediately and in order. The stdio pump polls its source while listeners exist. Return `Some(Broadcast::Changed(change))` for updates, `Some(Broadcast::End)` to finish listeners or `None` when idle. A denied publication ends the affected stream without sending the change.
- Use `client.cancel(id)` to unsubscribe. On graceful server shutdown deliver `driver.end_subscriptions()` before `shutdown`. A matching terminal result or server cancellation yields `Reply::Ended`. Abrupt transport loss carries no invented completion.
- Capture `client.subscriptions()` before closing. Reconnect using a fresh transport and client under the intended credentials. For each filter still wanted, call `listen` again and wait for its own acknowledgement. Refresh the catalog to cover changes missed while disconnected. Never carry cached results, retry handles or pending calls across sessions.

The [subscription protocol](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions) uses `io.modelcontextprotocol/subscriptionId`. The [stream implementation](../src/streams.rt) correlates numeric and string IDs separately. The host owns reconnection timing, event production and transport replacement.

## Limits and failure recovery

| State | Bound and recovery |
| --- | --- |
| Multi-round | Five retries, eight questions per round, eight pending server states per driver and 1 MiB cumulative request and input-required frames per operation. The earliest applicable client deadline, server grant and 120-second window bound work. Never renew a grant by prompting again. |
| Identity | One driver per immutable identity and registry. Start a fresh connection for new credentials. Parameter encoding, including member order, must match on retry. Call `invalidate` on both sides for policy changes. A gated driver also signals admitted work to stop. |
| Streams | Eight server subscriptions per driver, up to 32 URIs per filter. Client subscriptions share the eight pending slots. The client timeout covers the whole stream. Renew explicitly. |
| Backpressure | The stdio server tracks 16 unflushed frames and 4 MiB of payload. A full queue or two-second stall fails the transport. Keep a supervisor for blocked OS calls and noncooperative handlers. Custom transports must bound their own writers. |

Log local correlation IDs, counts and outcome categories only. Keep URLs, request state and answers out of diagnostics. After an ambiguous disconnect reconcile possible effects before retrying. To roll back, remove both hooks, restore the previous clients and restart connections. All state is in memory. Update exhaustive matches for `Input`, `Listening`, `Changed` and `Ended` and direct `Features` literals when upgrading. See [verification](verification.md#interaction-checks) for the evidence boundary.
