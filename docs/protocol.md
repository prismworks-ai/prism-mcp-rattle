# Protocol contracts and support plan

The baseline is [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28). **The P1.3 prototype validates individual exchanges.** The [server](server.md) and [client](client.md) support nine synchronous methods and [interactions](interactions.md) in memory and over stdio. The [loopback HTTP profile](remote.md) connects both via an optional host. The [TypeScript peer matrix](peer.md) covers the tool profile and [additional operations](primitives.md) in both directions. The [inventory](schema/inventory.json) records method names, directions and results. The [generated descriptors](../src/wire.rt) capture parameter shapes. Full scope means implementing both roles for the dated core and documenting every optional or deprecated surface. A support claim names a role, transport, revision, features and report. Extensions have separate version pins. See the [dated matrix](stability.md#coverage-by-operation) for tested directions and the [external suite results](stability.md#external-conformance-results) for known gaps.

## Message inventory

| Wire operation | Server obligations | Client obligations | Milestone |
| --- | --- | --- | --- |
| `server/discover` | Required method, versions, truthful capabilities, cache hints and optional server details | Optional call. Validate returned versions and capabilities. | P2 / P3 |
| `tools/list`, `tools/call` | Filter catalog, validate inputs before admission, typed content and structured results | Decode tools, validate arguments and outputs, separate tool errors from request errors | P2 / P3 / P4.2 / P4.3 |
| `resources/list`, `resources/templates/list`, `resources/read` | Visibility, URI and template validation, authorized reads, text and binary bounds | Page, expand templates, verify returned URI, MIME type and content limits | P4.2 / P4.3 |
| `prompts/list`, `prompts/get` | Argument validation, typed messages, safe embedded content | Treat returned content as untrusted data | P4.2 / P4.3 |
| `completion/complete` | Resolve prompt or template reference and bound suggestions | Supply argument and context, handle incomplete lists | P4.2 |
| `subscriptions/listen` | Validate filters, acknowledge, route permitted updates, end and clean up | Match acknowledgement and events by subscription ID, resubscribe on reconnect | P5 |
| `notifications/cancelled`, `notifications/progress` | Cooperative cancellation. Emit progress only for a supplied token. | Correlate by request ID or progress token as appropriate. Ignore late events. | P2 / P3 / P5 |
| `notifications/subscriptions/acknowledged`, `notifications/resources/updated` and `notifications/{resources,tools,prompts}/list_changed` | Acknowledge first, only deliver accepted filters | Check scope, invalidate affected cache entries, refresh on demand | P4.3 invalidation, P5 subscription lifecycle |
| Embedded `elicitation/create` | Request supported form or URL mode only | Require explicit host handlers, consent and origin checks | P5 |
| Embedded `sampling/createMessage` and `roots/list`, plus the server notification `notifications/message` | [Opt-in only](compatibility.md). One text prompt, local root URIs and an info notice | No automatic execution, file access or logging. Test each supported direction. | P7 |

Match this table against the [schema unions](schema/schema.ts) on every upgrade. Embedded input requests are distinct from top-level messages. The dated core has ten client request methods. No separate server-initiated JSON-RPC requests in this revision.

## Implemented wire checks

Run `python3 tools/verify.py --example` from the repository root. The [220 protocol cases](../tools/protocol_cases.py) exercise the [request path](../src/protocol.rt) and [response path](../src/response.rt) for `server/discover`, `tools/call` all four list operations and `subscriptions/listen`. Each client case supplies one original request and one candidate response. No pending-request store, automatic retry or fallback is involved.

| Boundary | Preview behavior | Example checks |
| --- | --- | --- |
| [Request identity](https://modelcontextprotocol.io/specification/2026-07-28/basic) | Accept strings or a JSON integer token of up to 256 bytes. Compare decoded strings exactly. Keep numbers separate from strings. Compare `-0` and `0` as equal and retain the original spelling in replies. | `"3"` versus `3`, adjacent integers above 2⁵³, omitted ID, null ID, escaped string, `1.0` and `1e0` |
| [Version selection](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) | Require a string in each request. Select only `2026-07-28`. Return `-32022` with the requested and supported versions for another string. A missing or mistyped field gives `-32602`. | Legacy and future versions, missing version and escaped version text |
| [Metadata](../src/metadata.rt) | Require an object for capabilities. Check key syntax, known capability object shapes, optional progress token and basic identity fields. Preserve the current request’s declarations without carrying them into the next one. Ignore unknown optional declarations for authorization. | Invalid prefix, missing capabilities, malformed identity and adjacent requests with different elicitation modes |
| Preview methods | Look up the generated descriptor. Check cursor, tool arguments, resource URIs, string prompt arguments and completion references. Check retry shapes before the driver verifies and consumes state. | Unknown method gives `-32601` after valid metadata. A malformed call gives `-32602`. A numeric SKU reaches the tool argument check and fails there. |
| [Responses](https://modelcontextprotocol.io/specification/2026-07-28/basic) | Match the typed ID first. Require a known `resultType` and check top-level payload shape against the original method. Distinguish a completed tool error from a JSON-RPC error. | Mismatched ID, missing or unknown result type, invalid cache fields and malformed tool content |
| [Input requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr) | Recognize `input_required` for `tools/call`, `resources/read` and `prompts/get`. Opted-in clients expose `Reply::Input` and wait for an explicit decision. Require opaque state or a nonempty input map. Check each elicitation against the originating capabilities. | State-only results, undeclared modes, malformed entries and deprecated input methods |
| Failure mapping | The request path constructs parse, invalid request, unknown method, invalid parameter and unsupported version errors. The response path recognizes all eight pinned codes, validates the two required data objects and preserves other peer errors separately. | Missing error ID cannot settle a request. A notification or peer response gets no reply. |

The [schema review](schema/README.md#reference-differences) maps every known discrepancy to a field rule and test. Whole-valued count fields accept integral decimal and exponent spellings. Correlation tokens retain the stricter spelling policy below.

**Local choices.** [MCP](https://modelcontextprotocol.io/specification/2026-07-28/basic) requires integer or string request IDs. The preview restricts numeric IDs and progress tokens to integer spelling. It rejects decimal and exponent notation even for mathematically integral values. The general JSON codec still preserves those numbers elsewhere. No conversion to floating point occurs. An invalid ID is omitted from the error reply. If an encoded reply exceeds 1 MiB the probe reports `reply_limit` locally.

**Diagnostics.** Each observation carries a process-local `op-N` identifier, a stable rule such as `correlation`, and a JSON Pointer such as `/id`. The empty pointer means the message root. The counter starts at 1 in each run and is independent of peer IDs. The final field is an expected wire error candidate or `-` for no reply. Diagnostics contain no peer values. Error payloads can contain a readable ID and requested version. Treat payloads as sensitive. The synthetic transport is described in the [probe guide](wire-decisions.md#protocol-probe).

**Scope.** A prepared request has passed wire checks only. The test adapter prepares a stock call in the [frozen catalog](catalog.md) with a synthetic principal. It drops the permit. The separate server driver consumes permits and invokes handlers. The driver rejects duplicate active IDs. [The interaction guide](interactions.md) covers the host consent boundary and actual retries. The [optional compatibility guide](compatibility.md) describes the registered query envelope and task host. External URI retrieval and broader interoperability remain open.

## Common rules

- Parse one UTF-8 JSON-RPC 2.0 object. Bound size, nesting, string length and numeric work. Reject duplicate keys and batches. Preserve string or numeric request IDs exactly. No response to a notification. A malformed envelope is distinct from an unknown notification.
- Use `params._meta` with `io.modelcontextprotocol/protocolVersion` and `io.modelcontextprotocol/clientCapabilities` for each request. Send `io.modelcontextprotocol/clientInfo` by default. Treat software details as self-reported. Ignore unrecognized optional metadata for decisions and never forward it blindly.
- Modern results carry `resultType`. Decode `complete` and permitted `input_required` results explicitly. Reject unrecognized variants without executing them. An absent discriminator defaults to complete only on the earlier revision path.
- Default to [private, zero-TTL cache hints](pagination.md) for discovery, lists, templates and resource reads. Maintain deterministic ordering and consistent scope per page. Bind opaque cursors to operation, filters, authorization context and snapshot. Discard pages on invalidation. Never cache multi-round retries. See [caching](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching).
- Tool input schemas require an explicit object type. The [Draft 2020-12 profile](json-schema.md) checks both directions using local references and bounded evaluation. Tool handlers return records. Clients can check structured results of any JSON type. This does not change request ID spelling rules.

## Target failure contract

The table describes the driver contract. See [wire checks](#implemented-wire-checks), [server behavior](server.md#lifecycle-and-limits) and [client outcomes](client.md#interpret-outcomes) for the implemented subset. The preview uses `-32000` for overload and expiry.

| Condition | Wire outcome | Handler entries |
| --- | --- | --- |
| Invalid JSON / invalid envelope / unknown request method | `-32700` / `-32600` / `-32601`. Omit unreadable ID. | 0 |
| Malformed tool call or unknown tool | `-32602` | 0 |
| Known tool, valid call envelope, invalid tool arguments | Complete result with `isError: true` and safe correction | 0 |
| Handler reports a business failure | Complete result with `isError: true` | 1 for that attempt |
| Unexpected internal failure | `-32603` with sanitized message when a response is possible | Record whether execution began |
| HTTP mirror mismatch or invalid [encoded value](remote.md#custom-header-values) | HTTP 400 and `-32020` | 0 |
| Missing required client capability | `-32021` with `requiredCapabilities` | 0 before dispatch |
| Unsupported modern version | `-32022` with `requested` and `supported` | 0 |
| Host denies access | Use applicable HTTP authorization response or hide a non-visible tool as unknown. Document the host policy. | 0 |

HTTP uses 400 for the last two protocol-specific validation errors as well. Preserve readable IDs. Authentication failures and protocol errors belong to different layers. See [tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) and [discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover).

## Interaction patterns

**[Multi-round requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr)** apply only to `tools/call`, `resources/read` and `prompts/get`. Require input requests, opaque state or both. Check capabilities on every round. Answer by server-assigned key, preserve original operation parameters, echo only the supplied state verbatim and allocate a fresh ID. Validate returned state and answers against the original subject, method, arguments, epoch and expiry. Use host-managed opaque references with integrity checks and atomic one-use redemption when needed. Bound rounds, elapsed time and aggregate bytes. Avoid irreversible effects before the final round.

**[Subscriptions](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/subscriptions)** begin with an acknowledged filter. Each event carries `io.modelcontextprotocol/subscriptionId`. No unsolicited deliveries. On graceful server teardown send the matching terminal result with that metadata. Handle abrupt closure without inventing a result. On stdio a server can send cancellation only to end a subscription. HTTP stream disconnect cancels its request. Releasing the connection does not roll back work.

## Transports and compatibility

[stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) uses newline-delimited messages and protocol-only stdout. The [test probe](wire-decisions.md) reads synthetic lines from stdin and prints diagnostics for the test runner. The separate [stdio adapter](../src/stdio.rt) supports split reads, multiple frames per read, progress, cancellation by typed ID and drain on clean EOF. Truncated final frames terminate the server.

[Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http) uses one POST per message. Handle JSON and request-scoped SSE, accepted notifications with 202 and empty body, and Origin validation. Check version, `Mcp-Method`, applicable `Mcp-Name` and declared `Mcp-Param-*` values against the same decoded request. Test header token rules, case collisions, missing or extra mirrors, absent optional values, nested property paths, safe integers, Unicode and sentinel escaping. Never route a handler using headers alone. No modern session ID, standalone GET stream or automatic stream resumption.

The separate [2025-11-25 adapter](compatibility.md#connect-a-legacy-peer) implements initialization, ping and tools over serial stdio in both directions. The HTTP classifier has unit tests only. For dual-mode clients probe using discovery before any effect. On stdio distinguish modern results and recognized modern errors from other probe errors or bounded silence. Do not key fallback solely to `-32601`. On HTTP inspect a 400 body for modern errors before legacy negotiation. Keep authentication failures terminal. Never downgrade a pinned modern connection or replay a submitted tool call to infer a version. See [versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning).

The [pinned Tasks extension](../tools/compat/pins.json) uses the protected host for deferred `tools/call` and polling via `tasks/get`, `tasks/update` and `tasks/cancel`. Task subscriptions are unsupported. The Rattle registry handles separately linked, namespaced query methods and cannot override core methods or the reserved Tasks namespace.
