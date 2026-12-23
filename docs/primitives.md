# Resources, prompts and completion

The [Rattle example](../src/primitive_demo.rt) serves a guide, a template for individual stock records and a prompt with a required SKU. Both the [client](client.md) and [server](server.md) use the same content types. The example uses synthetic data and never opens a URI.

A successful read may return `"contents": []`. Both roles require an array and check that each returned item matches the requested URI. Missing or null `contents` fails validation.

A failed read of an unknown or unauthorized resource returns `-32602` with the requested `data.uri`. Both cases use the same error. Treat error payloads as sensitive and keep URI values out of logs.

## Try a request

After [Docker setup](setup.md), run `python3 tools/client.py` for a supervised round trip through all six operations and both completion targets. To inspect individual JSON replies, run the following in a terminal at the project root.

```sh
python3 tools/serve.py --peer <<'MCP'
{"jsonrpc":"2.0","id":1,"method":"resources/templates/list","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}
{"jsonrpc":"2.0","id":2,"method":"resources/read","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},"uri":"stock://items/A17"}}
{"jsonrpc":"2.0","id":3,"method":"prompts/get","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},"name":"lookup","arguments":{"sku":"A17"}}}
{"jsonrpc":"2.0","id":4,"method":"completion/complete","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},"ref":{"type":"ref/resource","uri":"stock://items/{sku}"},"argument":{"name":"sku","value":"A"}}}
{"jsonrpc":"2.0","id":5,"method":"resources/read","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},"uri":"stock://items/B42"}}
MCP
```

Match by ID because an immediate rejection can arrive before an earlier queued reply. ID 1 lists `stock://items/{sku}`. ID 2 returns `Bw==`, the single byte 7 in base64. ID 3 returns five user messages. ID 4 suggests `A17`. ID 5 receives `-32602` without entering the read handler. Handler markers go to stderr. The default launcher without `--peer` still exposes just the stock lookup tool.

## Use the client

Import `crate::primitives::{self, *}`. Submit an `Operation` to the [client driver](../src/client.rt) and retain the returned request ID. For example, with a mutable client and a 5 second timeout, the [executable example](../src/primitive_demo.rt) uses the following call.

```rust
let id = client.request(&Operation::Resources, 5000).unwrap();
```

Pump `next_event` over stdio or exchange frames with `take_frame` and `receive` in memory. Match `event.id` before interpreting `Reply::Answer`. Production callers should handle errors explicitly. Discovery returns `Reply::Capabilities(Features)` for servers advertising any of the new capabilities and `Reply::Discovered` for tools alone. Review new variants when upgrading exhaustive matches.

| MCP request | Operation | Successful answer |
| --- | --- | --- |
| `resources/list` | `Resources` | `Resources` containing visible concrete records |
| `resources/templates/list` | `Templates` | `Templates` with URI patterns in `Resource.uri` |
| `resources/read` | `Read(uri)` | `Read` with text or base64 blob contents |
| `prompts/list` | `Prompts` | `Prompts` with typed argument definitions |
| `prompts/get` | `Get(name, arguments)` | `Prompt(description, messages)` |
| `completion/complete` | `Complete(reference, name, partial, context)` | `Completion(values, total, has_more)` |

`Arguments` is a list of unique string pairs. For completion, pass a `Reference::Prompt` name or `Reference::Resource` URI or template identifier. Send previous argument values in the context. Suggestions are untrusted data and confer no permission to read a URI or request a prompt.

## Register a service

Start from `service`, `authorize` and `handle` in the [demo](../src/primitive_demo.rt). The [public types](../src/primitives.rt) are included in the generated API reference. Declare concrete resources and templates separately. Each uses `Resource { uri, name, attributes }`. For prompts, declare each argument and its required flag. Use an empty `attributes` record when no optional metadata is needed.

```rust
let resources = vec![resource(GUIDE), resource("stock://hidden")];
let templates = vec![resource(PATTERN)];
let prompts = vec![prompt()];
let service = Service::new(resources, templates, prompts, true, authorize, handle).unwrap();
```

The boolean enables completions. `Driver::with_service(None, settings(), &service)` serves these operations without tools. Pass `Some(&catalog)` to combine them with a tool catalog. Serve with `driver.serve_stdio()` or run the same driver in memory. Use `Driver::new` for tools alone. Discovery derives capability flags from the configured registrations. The stock starter generator remains specialized to stock tools.

1. The [registry](../src/primitive_service.rt) checks the resource or prompt identity and arguments. Exact resource registrations take precedence. Multiple matching template routes fail closed. No URL, file or environment access takes place.
2. Policy receives host context, the exact operation and the registered target. For a template read the target is the pattern and `Operation::Read` contains the concrete URI. Inspect both. Return `None` to deny, or an exclusive expiry in the same monotonic milliseconds as `context.deadline`. List policy runs once per entry. A visible item still needs separate read, get and completion decisions.
3. Admitted work shares the eight-slot FIFO, deadline, cancellation and single worker with tools. The worker checks expiry again before entering the callback. Lists are built by the SDK. Only reads, prompt requests and completions enter the application handler. Poll `context.cancelled()` during long operations. Keep policy fast and free of side effects.
4. The [codec](../src/primitive_wire.rt) verifies the answer variant, payload and limits before release. Missing, invalid and denied targets share `-32602`. Disabled methods return `-32601` for well-formed calls. A callback failure or malformed output yields `-32603`. A failure after entry cannot undo effects.

## URI templates

`primitives::expand` supports scalar string bindings for unmodified, reserved, fragment, label, path, path-parameter, query and query-continuation expressions from [RFC 6570](https://www.rfc-editor.org/rfc/rfc6570). Prefix lengths count Unicode scalar values. Explode has scalar semantics. Missing variables are omitted. Use simple expansions for untrusted segments. Reserved expansion allows delimiters. Lists and associative array values are outside this profile.

```rust
let args = arguments("A17");
let uri = primitives::expand("stock://items/{sku}", &args).unwrap();
assert_eq!(primitives::bindings("stock://items/{sku}", &uri).unwrap(), args);
```

The demo helper `arguments` constructs a single `sku` pair. `stock://items/{sku}{?lang}` with `sku=A/猫` and `lang=en us` expands to `stock://items/A%2F%E7%8C%AB?lang=en%20us`. Server routing deliberately accepts a narrower syntax. Use simple variables, path segments and named parameters with explicit delimiters. Reserved, fragment, label and prefix expressions, repeated names and ambiguous adjacent captures are unsupported. Matching requires an exact decode and re-expansion. Keep names and escape spelling stable. Treat captures as untrusted input even after matching. Never concatenate them into paths or commands.

## Content and limits

A `Block` contains `Content::Text`, `Image`, `Audio`, `Link` or `Embedded` and optional attributes. Each prompt `Message` has a `User` or `Assistant` role and one block. `Contents` carries a URI and exactly one `Body::Text` or `Body::Blob`. Use the resource attributes on links. Optional annotations, icons, descriptions and metadata travel in typed records. Treat media, links, metadata and prompt instructions as untrusted. The SDK checks shape and encoding. It does not render media, enforce timestamp semantics or verify a file's true type. The test image and audio bytes are deliberately tiny synthetic transport fixtures.

For tools, call `driver.with_content(render)` before the first request. The renderer runs after the original handler returns a validated record and preserves that structured output. Rich or annotated blocks arrive as `Reply::Content` or `Reply::ContentError`. Legacy plain text and schema-checked record results retain their existing variants. A structured value received without an output plan has no schema guarantee.

| Boundary | Local profile |
| --- | --- |
| Lists and reads | Up to 64 definitions per server collection. [Paged lists and reads](pagination.md) use private hints with zero TTL by default. Reads require at least one item and the requested URI on every item. |
| Names and arguments | 128 UTF-8 bytes per name, 32 string pairs, 4,096 bytes per value. Prompt requests reject missing required and unknown arguments. |
| Templates | 2,048 bytes per URI or template, 32 variable occurrences, absolute ASCII URI spelling with percent-encoded UTF-8. URI checks are structural. |
| Content | 64 blocks, read items or messages, up to 512 KiB per text or base64 payload. Standard base64 with canonical padding. Image and audio require matching MIME families. MIME parameters are unsupported. |
| Suggestions | 100 values, each at most 4,096 bytes. An optional total is a safe nonnegative integer consistent with the returned count and `hasMore`. |
| Transport | [JSON and frame limits](wire-decisions.md) still apply to the entire message. Unsupported continuation inputs are rejected. |

The [official SDK test](peer.md) exercises the dated [resource](https://modelcontextprotocol.io/specification/2026-07-28/server/resources), [prompt](https://modelcontextprotocol.io/specification/2026-07-28/server/prompts) and [completion](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/completion) operations in both directions. The [page tests](../src/paging_tests.rt) exercise cursor and cache isolation. Use [interactions](interactions.md) to enable multi-round reads, prompt requests and subscriptions. These paths have executable tests. The stock proof's scope is unchanged.
