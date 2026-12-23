# Client and server architecture

**Proposed design** · [Protocol behavior](protocol.md) · [Implementation order](implementation-plan.md)

Keep the part that decides whether to invoke a handler small enough to inspect and prove. Build ordinary developer conveniences around it. A single-process application is the default. Extra services enter only when a feature needs shared state or a platform already provides them.

## What exists today

The [library entry point](../src/lib.rt) exposes [`stock::permits_stock` and `stock::decide_stock`](../src/stock.rt). The first checks supplied facts. The second checks decoded fields against one catalog slot and a host grant. Its return value is an optional key and SKU pair. [V1](verification.md) covers that decision.

The library also exports [`catalog`](catalog.md). A frozen snapshot owns sorted entries and compiled [input and output plans](../src/schema.rt). Preparation gives the host policy a borrowed view of one entry and the validated input. A successful permit retains that entry by reference and owns the input and host context. Its consuming `invoke` is the only catalog call site for the handler. Replacing the snapshot cannot redirect that call. The [driver](server.md) adds host visibility, per-connection attempt IDs, deadline checks and cooperative cancellation. Atomic replacement across connections remains host work.

The [schema API](json-schema.md) shares one compiler and evaluator across catalog and client boundaries. [Compilation](../src/schema_rules.rt) indexes local resources, links references and rejects unsupported keywords before a contract is usable. Each [validation](../src/schema_eval.rt) creates a fresh work budget, dynamic scope stack and per-location coverage for successful branches. Exact [decimal](../src/decimal.rt) and bounded [pattern](../src/pattern.rt) operations run inside that process. The evaluator cannot fetch a URI or call host policy. The client retains the submitted output plan until the request retires.

The [pager](../src/paging.rt) owns one visible snapshot per list on a driver with a fixed identity and immutable registries. It rechecks visibility before resolving an opaque handle. Queued pages carry expiry and generation to the writer. Each client owns a [private cache](../src/cache.rt) and tracks page identities independently of the cache TTL. Cache hits pass through the same response and contract checks as network events. The [paging guide](pagination.md) describes refresh, invalidation and identity changes.

The [primitive registry](../src/primitive_service.rt) freezes definitions separately from the tool catalog. `Driver::with_service` can expose either the registry alone or both. The [shared codec](../src/primitive_wire.rt) maps the six additional methods to typed `Operation` and `Answer` values and handles content for tools and prompts. The registry resolves a target against these definitions, passes the exact operation and the registered identity to policy, then binds that operation, context and grant expiry to queued work. Lists filter each entry independently. Reads never fall through from a denied direct registration to a template. Overlapping matches fail closed. Validated results return to the same writer and ID as tool results.

The [interaction store](../src/rounds.rt) is private to one driver. A retry consumes an opaque handle before authorization. It can transfer validated answers and the earlier expiry, never a permit. The driver prepares a new permit and consults the gate before scheduling the worker. Track attempts separately from complete answer batches. An incomplete batch consumes budget but cannot advance the gate. If answers arrive without a handle, discard them and allow only a fresh challenge or rejection. [Subscriptions](../src/streams.rt) live separately from work slots. A new endpoint starts empty. The [stdio pump](../src/stdio.rt) owns delivery order, tracks outstanding bytes and observes flush acknowledgements from a separate writer.

The [example executable](../src/main.rt) exercises these paths.

1. The [test probe](../src/probe.rt) reads synthetic input in bounded chunks. [Framing](../src/framing.rt) supplies one UTF-8 line to the [JSON codec](../src/json.rt). The [classifier](../src/envelope.rt) identifies its envelope. The probe returns a diagnostic label and re-encoded JSON for comparison by the test runner.
2. [Generated descriptors](../src/wire.rt) list the parameter names and result alternatives for discovery and tools. The [build-time generator](schema/README.md) checks both pinned input digests and applies the [reviewed differences](schema/README.md#reference-differences) before emitting descriptors from TypeScript. The derived JSON Schema is an optional validation aid. Its ten descriptors include [additional operations](primitives.md) and `subscriptions/listen`. The executable needs no TypeScript runtime.
3. [Request preparation](../src/protocol.rt) checks [per-message metadata](../src/metadata.rt) and the generated method lookup. The test adapter passes decoded fields into the same catalog preparation path as local callers. It drops the permit after observing admission.
4. [Response interpretation](../src/response.rt) takes the originating request explicitly. It checks ID correlation before reading a result or protocol error. The typed outcome borrows the payload. The [client](../src/client.rt) retains each originating request, its deadline, optional progress token and output validator until retirement. It never automatically replays a call.
5. The [local tutorial](../src/catalog_demo.rt) invokes the stock handler and checks the typed result. [Regression cases](../src/catalog_tests.rt) exercise a second registration, policy denial, expiry, catalog replacement and invalid outputs.
6. The [server](../src/server.rt) accepts direct calls and discovery-first traffic. Its [stdio adapter](../src/stdio.rt) separates input framing, the event loop and a single handler worker. Only the event loop mutates request state. A dedicated writer flushes [encoded replies](../src/replies.rt) in submission order. It tracks one running permit and FIFO work for a combined limit of eight calls. Bounded channels apply backpressure. Cancellation drops queued permits or signals the running context. Terminal outcomes after cancellation or timeout are suppressed.
7. The optional [TypeScript peer](peer.md) starts the same executable in a two-tool profile. The second registration reuses the stock schema texts with a distinct key, action, authorization rule and handler. The harness checks each outbound request and compares per-attempt handler observations independently of results. The reverse direction runs the [Rattle client](../src/client_demo.rt) against the [official SDK server fixture](../tools/peer/server.mts). The host connects the pipes directly. The [runner](../tools/peer_checks.py) compares the observed targets, outcomes and entries in both directions and checks independent expectations. Only test tooling depends on the TypeScript SDK.
8. The [client transport](../src/client_io.rt) shares bounded line framing with the server. A single owner drives state transitions. Background workers move frames through bounded channels. The writer marks possible delivery and checks liveness before writing. Cancellation retires the ID and requests remote cancellation when delivery is possible. The [host](client.md#transport-and-lifetime) owns both subprocesses, exclusive stdio access and shutdown escalation.
9. [In-memory testing](../src/testing.rt) sends a single tools call through an idle driver and checks the response category and contents. These assertions can execute handlers. The [starter](../starter/README.md) records independent entry markers and keeps the [dry-run path](../starter/demo.rt) separate. The explainer uses a compiled input plan and a fixed synthetic predicate. It never prepares a permit. The [generator](../starter/definitions.py) builds stock adapters, fixtures and registry entries from a single closed definition for each tool.

10. The [primitive tutorial](../src/primitive_demo.rt) drives both roles, checks five content kinds, validates returned URIs, and exercises policy denials, invalid roles, duplicate identifiers, stale grants and queued cancellation. The same operations run through both TypeScript fixtures.

11. The [interaction tutorial](../src/interaction_tests.rt) exercises the gate, explicit host decisions, filter acknowledgement, listener lifecycle and output limits. The client never launches a browser.

12. The optional [Streamable HTTP host](remote.md) binds one endpoint to an immutable principal and catalog. The [client bridge](../tools/remote/client.py) maps a request to one HTTP exchange. The [edge](../tools/remote/server.py) validates transport metadata and credentials before leasing a bounded [worker](../tools/remote/workers.py). A cursor or interaction handle pins that worker until redemption, expiry or teardown. Unrelated requests can reuse the same JSON-RPC ID safely. Terminating one exchange cancels only its worker. TLS, issuer discovery and access-token verification stay outside the Rattle proof.

The following diagram and flows describe the target SDK.

## Dependency direction

```text
Application      server builder / typed client / extension definitions
                          |                         |
Runtime          server driver                client driver
                   |          \                /       |
Host ports     policy, time,   decision core       transport adapter
               state, tools           |            stdio or HTTP
                              revision rules
                                      |
                           wire types and JSON
                                      ^
Build only         pinned schema -> generator -> reviewed output
```

The diagram shows logical boundaries. Begin in one Rattle workspace. Split distributable modules only for an optional dependency, distinct proof boundary or independent consumer. Keep build tooling off the request path.

| Planned area | Owns | Hard boundary |
| --- | --- | --- |
| `schema/` and `generator/` | Pinned inputs, normalized representation, reproducible diffs | No execution of input declarations. See [provenance](schema/README.md) for current input location. |
| `wire/<revision>/` | Generated payloads, JSON codec, method descriptors | Preserve unknown data and exact IDs. No policy, networking or runtime reflection. |
| `core/` | Pure decisions, error mapping, capability checks, finite state transitions | No clock reads, sockets, global registries, callbacks or secret lookup. |
| `server/` | Compiled catalog, request driver, handler invocation and output checks | One invocation site per handler kind. All transports use it. |
| `client/` | Correlation, discovery, paging, continuations and typed results | Never trusts a peer's tool descriptions or instructions as authorization. |
| `transport/` | Framing, deadlines, write queues, disconnects and HTTP evidence | Cannot call handlers directly. |
| `extensions/` | Opt-in descriptors and handlers | Cannot shadow core methods or override admission. |
| `proofs/`, `tests/` and `examples/` | Implementation-linked contracts, portable fixtures, peer tests, tutorial apps | Keep test-only bypasses out of distributable builds. |

Directory names describe the target. Choose exact package and compiler syntax after the toolchain experiment.

## Server flow

1. **Freeze a catalog.** Reject duplicate names, invalid schemas, missing policies, incompatible extensions and conflicting HTTP header annotations before listening. Compile one immutable entry per tool with a stable internal key, validated input/output plans, policy key and handler. Publish an atomic snapshot with an epoch. In-flight requests retain their snapshot.
2. **Receive a bounded event.** Transport applies byte and time ceilings and authenticates where applicable. Keep trusted host identity separate from peer-supplied metadata. Decode one JSON value, validate the envelope and select a revision. Handle cancellation and notifications on their own path.
3. **Prepare.** Check metadata, request shape and HTTP mirrors, then resolve the tool against the visible catalog. Validate and decode arguments once. Produce a rejection or a candidate referencing the snapshot, exact typed values and action. Apply quotas before expensive work. Do not leak invisible tool names.
4. **Authorize.** Ask the host for a decision bound to subject, tenant, action, validated parameters, catalog epoch and expiry. A timeout or unavailable policy yields no permit. Check freshness again at admission. Human approval, if required, belongs to this boundary. Never derive authority from a progress token or client name.
5. **Decide.** A pure function consumes candidate, decision and current cancellation/deadline state. Return `Reject`, `NeedInput` or `Invoke`. Only the core can construct an invocation permit. Bind it to this request instance and entry. The preview compiler rejects a second invocation of one permit. A driver invariant across attempts still needs proof.
6. **Execute once per admitted attempt.** The driver consumes the permit and calls the exact stored handler with the validated value. Never resolve by mutable name a second time. The host must recheck sensitive permissions at the point of effect. A policy can change after admission.
7. **Finish.** Check output against the declared contract, redact diagnostics, preserve the request ID and enqueue one terminal outcome unless the transport has closed or the request is cancelled. Clean up permits, timers, buffers and pending state on every exit. Output failure cannot undo an effect.

For `tools/list`, use the same snapshot and visibility policy, then stable ordering and bounded paging. Listing is never authorization to call. For reads, prompts and completions, reuse the driver with distinct typed operations. A subscription owns a bounded stream, never an open invocation permit.

## Client flow

The [client](client.md) tracks each wire attempt separately. [Interactions](interactions.md) extend a logical operation across fresh IDs and associate a subscription with its opening ID.

| State | Transition |
| --- | --- |
| Configured | Select revision policy, transport, credentials, limits and explicitly installed input handlers. |
| Ready | Probe when configured. Validate discovery and derive usable features from local support and peer advertisement. Permit direct modern requests. |
| Pending | Allocate an ID, install correlation before write, attach current metadata, send and track cancellation and deadline. |
| Awaiting input | Suspend only this logical operation. Check supported input kinds, collect consent and typed answers, retry with a fresh ID under the original deadline. |
| Streaming | Correlate progress and subscription events, deliver with backpressure, handle cancellation and termination. |
| Terminal | Validate result kind, schema and output. Remove the pending entry exactly once. Ignore late duplicates with a bounded diagnostic. |

An operation reference can span multiple wire IDs. Key pending entries by transport instance, direction and typed ID. String `"1"` and numeric `1` differ. On reconnect use a fresh instance. Never automatically retry an ambiguous side effect. Expose an unknown execution disposition to the caller.

## State and scale

| State | Scope and lifecycle | Scaling rule |
| --- | --- | --- |
| Revision tables and catalog | Immutable per build or epoch | Swap atomically. Reject stale cursors and incompatible continuation epochs. |
| Identity, capabilities and policy | Current request | Rebuild every time. No last-client global state. |
| Pending requests and queues | Process or live stream | Bound size, age and output bytes. One ordered writer per stream. |
| Cache | Optional, local by default | Partition by authorization context. Disabling it must preserve correctness. |
| Continuations | Opaque expiring state, optional host store | Shared atomic redemption for one-use state across replicas. Do not rely on sticky routing. |
| Notifications | Live subscriptions owned by the connected process | A shared event source may fan out. Reapply visibility per delivery. |
| Optional durable tasks | Host storage with owner, expiry and transition version | Use atomic updates and reconciliation. Never require this store to start a basic server. |

## Extension contract

The [implemented registry](../src/extensions.rt) supports precompiled synchronous queries. Each method maps to one action. The driver validates input, checks the trusted principal, calls the pure provider and validates output. No handler may perform blocking work or initiate an effect. Client discovery selects supported settings and dependencies. Per-request declarations constrain server dispatch. Disabled features have no dispatch entry.

[Compatibility profiles](compatibility.md) have different lifetimes. Deprecated inputs use the existing continuation boundary. The separate legacy adapter owns one stdio child per session. The protected Tasks host commits owner-bound work before returning a handle. A scheduler claims a generation before starting a fresh Rattle worker. Only that live generation can publish a result. After an uncertain exit the operator reconciles the claim. The modern path needs no store or legacy session. These host boundaries remain outside V1.

A descriptor declares its namespaced identifier, compatible revisions, advertised settings, methods, request and response schemas, capability predicates, policy actions, limits and example corpus. Resolve dependencies and reject cycles at startup. Intersect local configuration with advertised support on each request. Unknown extensions remain inert. Fall back to core behavior only when semantics are unchanged. Reject operations whose required extension is absent.

Use compiled-in providers and explicit host interfaces. A custom transport supplies authenticated context and the same event model, then passes framing, cancellation and routing tests. An observer may consume redacted events but cannot change admission. A new feature that needs a bypass requires redesign.

## Decisions to revisit

| Decision | Reason | Revisit when |
| --- | --- | --- |
| Check the pure decision before the entire codec | Delivers a falsifiable, reviewable theorem early | Byte-level correctness becomes the limiting trust assumption. |
| Generate wire data, handwrite behavior | Protocol rules exceed the TypeScript type system | A richer upstream machine-readable rule source is available. |
| Keep HTTP and identity behind adapters | Avoid coupling the proof to changing I/O dependencies | A native implementation passes the same contract and operational tests. |
| Default to the modern revision | Removes hidden downgrade and session state | A named peer requires a tested compatibility adapter. |
| Prefer one executable for stdio | Reduces setup and failure modes | A target lacks native runtime support. Qualify a separate process bridge independently. |

Record any reversal with the affected feature, alternative, migration, tests and impact on previously published proofs.
