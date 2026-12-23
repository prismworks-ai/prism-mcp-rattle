# Reference inputs and upgrade procedure

The source package includes the unmodified upstream [TypeScript](schema.ts) and [JSON Schema](schema.json). Both are pinned in [pin.json](pin.json). The [dated protocol](https://modelcontextprotocol.io/specification/2026-07-28/basic) identifies the TypeScript declarations as the source of truth for message shapes. Apply the normative text for behavior and constraints that the types alone cannot express.

| Input | Pin |
| --- | --- |
| MCP revision | [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28) |
| Upstream source | [modelcontextprotocol/modelcontextprotocol at 2bbace5](https://github.com/modelcontextprotocol/modelcontextprotocol/tree/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28) |
| [TypeScript](https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.ts) SHA-256 | `862681b71ee6323250ee47741796e6c7503c1649bfdaa303748fb39323028464` |
| [JSON Schema](https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.json) SHA-256 | `2e3a8972df2154523045cd33e388f8856b3505cbcd7d38d048f3cd3cf6c5d937` |
| Review | Both inputs checked by digest. All 41 structural differences reviewed on 2026-12-23. |
| Redistribution | Review the [upstream licensing record](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/LICENSE) and the [retained license copy](../../notices/MCP-LICENSE) before public distribution. Track provenance of derived outputs separately. |

## Regenerate or check the inventory

The Docker quickstart uses the generated files already in the checkout. For schema work, use Node.js 22+ with npm in a terminal at the project root. The [lockfile](../../tools/schema/package-lock.json) pins TypeScript 7.1.2 for strict, no-emit type checking. For declaration parsing, `typescript-ast` is an npm alias for TypeScript 5.9.3. It supplies the [compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) the generator uses for source positions, syntax and JSDoc without executing the input or fetching its references. The test command runs the new compiler only after checking the pinned files.

```sh
npm --prefix tools/schema ci --ignore-scripts --no-audit --no-fund
npm --prefix tools/schema test
```

After an intentional change to the generator or a reviewed schema upgrade, regenerate both outputs together. Inspect the diff, then rerun the example and the full [verification suite](../setup.md).

```sh
npm --prefix tools/schema run generate
npm --prefix tools/schema run check
python3 tools/verify.py --example
```

- [`inventory.json`](inventory.json) records 155 types, 10 constants, 8 error codes and 21 unique method names. There are 10 client requests, 8 notification names and 3 embedded requests. Cancellation appears once with two senders. Keys are scoped to the revision. Source positions use one-based line and column. The inventory retains bases and references so a change to a shared declaration appears once.
- [`wire.rt`](../../src/wire.rt) provides internal descriptors for ten methods covering discovery, tools, [resources, prompts and completion](../primitives.md) and [subscriptions](../interactions.md). They list required and optional parameter names after inheritance and identify possible result types. No generated code grants permission or selects a handler.
- [`parse.mjs`](../../tools/schema/parse.mjs) supports the declaration subset in this pin. It records intersections and unions as separate branches and follows aliases and interface bases for field lookup. Unsupported syntax stops generation with the source location. This is a restricted reader with explicit checks, not a general TypeScript type checker.
- The Docker verifier checks both input digests and the descriptor provenance marker. The npm check regenerates both outputs in memory and compares every byte. Run it after editing the generator or generated files.

## Reference differences

After the npm install above, run these commands from the source root. The first prints all 41 locations and their decisions. The second emits a standalone JSON Schema document containing `$defs`. Neither command needs network access.

```sh
node tools/schema/compare.mjs
mkdir -p build
node tools/schema/compare.mjs --emit > build/aligned.schema.json
```

Use a specific definition as the validation entry point. For example, load the emitted document, then construct a schema with its `$defs` and `"$ref": "#/$defs/CallToolRequest"`. Validating against the document root alone imposes no message shape. The export is a PrismWorks derivative. Keep the upstream files and their digests intact.

The [comparator](../../tools/schema/compare.mjs) walks definition names, fields, required sets, literals, references and union shapes. The [review](../../tools/schema/alignment.mjs) matches each finding by both path and difference, including inherited fields. A new, duplicate, missing or changed finding stops the check and generation. Changes to the reviewed lower bounds also require a new decision. Re-pinning cannot silently accept a changed set of named result tags or stop reasons. The schema test runs in CI. The totals below count inherited uses, including two separate findings on `JSONValue`.

| Locations | Field | Wire decision | Regression coverage |
| ---: | --- | --- | --- |
| 2 | `RequestId`, `ProgressToken` | The protocol requires strings or integers. Keep strings distinct from numbers. The local profile requires integer spelling, preserves the token and matches numeric `-0` to `0`. | [ID, token and correlation probes](../../tools/protocol_cases.py) |
| 1 | `Error.code` | Integer spelling. The typed client requires a signed 64-bit value. Preserve unknown application codes. Never classify a fraction as an error code. | [Error probes](../../tools/protocol_cases.py) |
| 7 | `CacheableResult.ttlMs` and six concrete results | Whole nonnegative milliseconds through `u64::MAX`. Reject missing, fractional or overflowing TTLs. Cap local retention at one day. Zero is immediately stale. | [All six reply shapes](../../tools/protocol_cases.py), [cache expiry](../../src/paging_tests.rt) |
| 3 | `Resource.size`, `ResourceLink.size`, `CompleteResult.completion.total` | Nonnegative counts through 2⁵³−1 in the SDK. Check consistency with completion count and `hasMore`. | [Size and total probes](../../tools/protocol_cases.py) |
| 1 | `CreateMessageRequestParams.maxTokens` | Whole token budget. The optional local sampling profile accepts 1–1,024. | [Sampling bounds](../../src/extension_tests.rt) |
| 6 | `StringSchema` length limits and both multi-select schemas’ item limits | Nonnegative integer constraints. Count Unicode characters for strings and elements for selections. Reject invalid constraints before accepting answers. | [Form boundaries](../../src/interaction_tests.rt) |
| 1 | `ElicitResult.content[]` | Allow fractional numbers for `number` fields. Validate against the original form, including `integer` fields. Null is not a form value. | [Typed submissions](../../src/interaction_tests.rt) |
| 2 | `JSONValue` number and null branches | Preserve fractional numbers and explicit nulls recursively. Required objects still require objects. | [Extension data](../../tools/protocol_cases.py), [independent checks](../examples/check.py) |
| 17 | `ResultType` and 16 result fields | The structural type stays open. Modern replies must carry a recognized tag. Dispatch `complete` or a permitted `input_required`. Reject unknown tags and keep earlier-revision fallback separate. | [Result and method probes](../../tools/protocol_cases.py) |
| 1 | `CreateMessageResult.stopReason` | Accept known and provider-specific strings subject to the local length limit. A reason never authorizes a follow-up action. | [Sampling metadata](../../src/extension_tests.rt) |

The derived schema restores `number` in both affected unions and `null` in `JSONValue`. It adds nonnegative minima for sizes, totals and form limits and preserves the named alternatives as examples on open strings. The [exact decimal decoder](../../src/decimal.rt) accepts `2.0` and `2e0` as counts while rejecting `2.1`. No binary floating-point conversion or expansion of large powers is required. See the [request ID policy](../protocol.md#implemented-wire-checks), [progress rules](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/progress) and [form rules](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation).

To compare both shapes independently, run the following with Node dependencies installed. This checks twelve focused cases with a Draft 2020-12 validator and the seven stock exchanges against the upstream definitions.

```sh
uv run --no-project --with jsonschema==4.25.1 python docs/examples/check.py --aligned
```

Structural validation cannot establish request correlation, method-specific behavior, SDK budgets, form history, authorization or general schema equivalence. The [wire tests](../verification.md) exercise those boundaries separately. The generation contract below describes the longer-term target. Typed payload and codec generation remain open.

## Generation contract

1. Pin a build-time TypeScript parser. Read declarations without executing source. Resolve aliases, literal constants, inheritance, intersections, indexed fields, optional fields, generics used here, utility types and discriminated unions. Retain source locations and deprecation tags. Fail on an unsupported construct with path and span.
2. Build a revisioned intermediate representation with stable symbol IDs. Represent required, optional, explicit null, open objects, exact numeric IDs, opaque JSON and open discriminants distinctly. Maintain separate namespaces for JSON-RPC envelopes, method payloads, embedded input requests and extension data.
3. Compare with the pinned JSON Schema definitions. Flag lost restrictions, ambiguous overlaps and new fields for human review. Maintain a separate behavior table with normative section, predicate, direction, error mapping and fixture. For example `resultType` accepts a string in the types, but handling an unknown result requires an explicit runtime decision.
4. Emit deterministic Rattle records, tagged variants, codecs, method descriptors, reference pages and contract **signatures**. Keep checked-in outputs reviewable and reproducible without a runtime TypeScript dependency. Handwrite semantic rules and proofs outside generated directories. Never generate assumptions that assert the intended result.
5. Regenerate twice in clean trees, compare bytes and fail CI on drift. Exercise official examples, this project's negative corpus and an independent implementation. Generated encoders testing their own decoders cannot establish interoperability.

## Adding another revision

Stage inputs under a new dated directory. Record source, hashes, notices and supported feature inventory. Diff required fields, defaults, errors, removed methods and transport rules. Classify changes as wire, behavioral, public API or proof changes. Route by explicit revision before interpretation. Add cross-version rejection cases, rerun affected proofs and publish migration examples. Keep the previous adapter until its documented retirement. Roll back by selecting the prior artifact and manifest together.

Resolve apparent contradictions by recording both normative references, isolating the case and requesting review. Do not silently accept a wider shape, edit upstream bytes or adopt the moving draft in CI.
