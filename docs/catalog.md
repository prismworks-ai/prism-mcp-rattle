# Register and call a tool locally

Run `python3 tools/verify.py --example` after [setting up Docker](setup.md). Look for `catalog: ok`. The [tutorial](../src/catalog_demo.rt) registers `stock.lookup`, authorizes the exact SKU `A17` for a synthetic principal and returns seven units. The [regression tests](../src/catalog_tests.rt) add a second tool with an integer and an optional boolean.

## The call path

Here is the body of `tutorial`. The helpers in the same file supply the registration, policy and host context. The numeric ticks make the expiry checks reproducible.

```rust
let catalog = catalog::freeze(1, vec![lookup()], policy).unwrap();
assert_eq!(catalog.names(), vec!["stock.lookup"]);
assert_eq!(catalog.schemas("stock.lookup"), Some((INPUT, OUTPUT)));
let permit = catalog.prepare("stock.lookup", r#"{"sku":"A17"}"#, host(1), 10).unwrap();
let output = permit.invoke(11).unwrap();
assert_eq!(output, vec![("units".to_string(), Scalar::Integer(7))]);
```

To try your own registration, copy `lookup` in that file and change the following together. Run the example again from the project root. Use `unwrap` only for expected successes in the demo.

1. Define a [`Tool`](../src/catalog.rt) with a stable nonzero key, name, policy action, input and output schema texts and handler. The handler takes `(&Context, &Record)` and returns `Result<Record, ()>`. A record is a vector of named `Scalar` values. Match fields by name because JSON object order is insignificant. There is no per-tool struct generation.
2. Freeze all tools together with a nonzero revision and a policy callback. Each snapshot accepts 1–64 tools. Keys and case-sensitive names must be unique. The preview limits both names and action identifiers to 1–128 ASCII letters, digits, underscores, dots or hyphens. Any error rejects the entire snapshot. Use a new epoch for a replacement and keep the old snapshot alive until its work drains.
3. Use `Context::new(tenant, subject, attempt, deadline)` for standalone calls. Provide trusted `Context` values for the tenant, subject and fresh attempt, all nonzero, plus an exclusive deadline. Use a single host monotonic clock for preparation, invocation, deadlines and policy expiry. Identity, unique attempts, epoch management and honest clock readings are host responsibilities. Peer metadata and JSON-RPC IDs do not grant access.
4. Inspect the immutable `Candidate` in the policy. Check the epoch, key, name, action, context and validated fields against independent host authority. Return `None` on denial or policy failure and `Some(exclusive_expiry)` on approval. In the tutorial only the approved stock key and SKU pass [the stock decision](verification.md).
5. Pass a fresh tick to `invoke`. The permit owns the context and typed arguments and borrows the original registration. Invocation consumes it and checks for clock regression since preparation, expiry and deadline before calling the handler. Replacing a catalog cannot redirect a pending permit. It also does not revoke that permit. Recheck sensitive permissions at the point of effect.

## Schema subset

The [Draft 2020-12 guide](json-schema.md) covers the validator, limits, local references and differences from the standard. The compiler builds both plans at registration. Tool inputs require an explicit `"type":"object"`. Output schemas must be objects and this handler interface always returns a record. For closed contracts, specify `additionalProperties: false` or use `unevaluatedProperties: false` after composition. Extra fields are otherwise legal. Always authorize the exact operation and validated fields.

`Record` is a list of name and `Scalar` pairs. Values can be `Text`, `Boolean`, `Integer`, `Number`, `Null`, `Object` or `Array`. Signed 64-bit integer tokens decode as `Integer`. Other numeric spellings such as `1.0`, `1e0` and larger integers arrive as `Number(String)` even when they satisfy `type: integer`. Update exhaustive matches to cover the new variants. Typed number tokens are syntax checked before encoding. Duplicate names at any depth fail, including equivalent escaped keys. Missing fields remain absent and defaults never modify arguments.

An omitted `arguments` member behaves like `{}`. Pass `"{}"` explicitly to local `prepare`. The stock starter still generates the two specialized SKU and units adapters. Use the catalog directly for other shapes. See the [nested contract test](../src/catalog_tests.rt) for array and object values.

## Handling failures

| Local error | What happened |
| --- | --- |
| `InvalidCatalog`, `InvalidTool`, `Duplicate` | Fix the host configuration before serving. |
| `InputSchema` or `OutputSchema` | Includes the tool key and a `SchemaError`. Inspect `Unsupported`, `Invalid` or `Limit` locally. |
| `Unavailable`, `InvalidInput`, `Stale` | No handler entry. Unknown names and policy denials share `Unavailable`. Invalid arguments can fail before policy. |
| `Handler` or `InvalidOutput` | The handler ran and effects are possible. The SDK withholds an invalid record. Avoid automatic retries. |

`names` and `schemas` are host inspection helpers. Filter visibility before exposing a list or a validation error to peers. A host that calls `prepare` twice can obtain two permits. The full [verification command](verification.md) checks that the compiler rejects two invocations of one permit. Deduplication, cancellation, durable effects and a proof of driver behavior remain open.

The [protocol probe](protocol.md#implemented-wire-checks) discards permits after checking admission. The local tutorial calls a handler directly through the permit. The [server driver](server.md) takes a separate path through the same catalog, consumes the permit and sends a validated result.
