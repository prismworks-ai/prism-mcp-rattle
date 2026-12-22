# Reference inputs and upgrade procedure

The original [schema.ts](schema.ts) is the upstream type reference. Keep its bytes intact. It is neither the TypeScript SDK implementation nor a complete behavioral specification.

| Input | Pin |
| --- | --- |
| MCP revision | [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28) |
| Upstream source | [modelcontextprotocol/modelcontextprotocol at 2bbace5](https://github.com/modelcontextprotocol/modelcontextprotocol/tree/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28) |
| [TypeScript](https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.ts) SHA-256 | `862681b71ee6323250ee47741796e6c7503c1649bfdaa303748fb39323028464` |
| [JSON Schema](https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.json) SHA-256 | `2e3a8972df2154523045cd33e388f8856b3505cbcd7d38d048f3cd3cf6c5d937` |
| Review | Local TypeScript compared byte for byte on 2026-12-21. JSON Schema is a separate validation input, fetched by digest for the example check. |
| Redistribution | Review the [upstream licensing record](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/LICENSE) and the [retained license copy](../../notices/MCP-LICENSE) before public distribution. Track provenance of derived outputs separately. |

## Regenerate or check the inventory

The Docker quickstart uses the generated files already in the checkout. For schema work, use Node.js 22+ with npm in a terminal at the project root. The [lockfile](../../tools/schema/package-lock.json) pins TypeScript 5.9.3. The generator uses the [TypeScript compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) to parse declarations without executing the input or fetching its references.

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
- The Docker verifier checks the source digest and descriptor provenance marker. The npm check regenerates both outputs in memory and compares every byte. Run it after editing the generator or generated files.

## Reference differences

Use the pinned JSON Schema as a second input. The following commands download the file under the ignored `build/` directory. The comparison and fixture checker verify the digests in [`pin.json`](pin.json).

```sh
mkdir -p build
curl -fsSL https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.json -o build/schema.json
node tools/schema/compare.mjs build/schema.json
```

The [structural comparison](../../tools/schema/compare.mjs) checks definition names, object fields, required sets, literal values, references and union shapes used here. A digest failure or unexpected mismatch stops the command. The current report flags 41 locations, counting inherited fields. These are review items, not 41 independent specification defects.

| Locations | Finding | Implication |
| --- | --- | --- |
| 22 | TypeScript `number` becomes JSON Schema `integer`, including `RequestId` and `ProgressToken` | The preview accepts strings and integer tokens. It keeps integer spelling for replies and compares `-0` as equal to `0`. See [ID policy](../protocol.md#implemented-wire-checks). |
| 18 | Named alternatives plus `string` become a plain string, including `ResultType` | The preview rejects unknown result tags. Future extensions require explicit negotiation. |
| 1 | The `JSONValue` type includes `null` but the corresponding JSON Schema alternatives omit it | Keep null distinct from omission. Review the applicable field rule before validation. |

This check does not establish semantic equivalence or validate every JSON Schema keyword. Keep behavioral decisions in the [protocol guide](../protocol.md) and cover them with independent cases. The generation contract below describes the longer-term target. Typed payload generation, codec generation and automated CI gates are still pending.

## Generation contract

1. Pin a build-time TypeScript parser. Read declarations without executing source. Resolve aliases, literal constants, inheritance, intersections, indexed fields, optional fields, generics used here, utility types and discriminated unions. Retain source locations and deprecation tags. Fail on an unsupported construct with path and span.
2. Build a revisioned intermediate representation with stable symbol IDs. Represent required, optional, explicit null, open objects, exact numeric IDs, opaque JSON and open discriminants distinctly. Maintain separate namespaces for JSON-RPC envelopes, method payloads, embedded input requests and extension data.
3. Compare with the pinned JSON Schema definitions. Flag lost restrictions, ambiguous overlaps and new fields for human review. Maintain a separate behavior table with normative section, predicate, direction, error mapping and fixture. For example `resultType` accepts a string in the types, but handling an unknown result requires an explicit runtime decision.
4. Emit deterministic Rattle records, tagged variants, codecs, method descriptors, reference pages and contract **signatures**. Keep checked-in outputs reviewable and reproducible without a runtime TypeScript dependency. Handwrite semantic rules and proofs outside generated directories. Never generate assumptions that assert the intended result.
5. Regenerate twice in clean trees, compare bytes and fail CI on drift. Exercise official examples, this project's negative corpus and an independent implementation. Generated encoders testing their own decoders cannot establish interoperability.

## Adding another revision

Stage inputs under a new dated directory. Record source, hashes, notices and supported feature inventory. Diff required fields, defaults, errors, removed methods and transport rules. Classify changes as wire, behavioral, public API or proof changes. Route by explicit revision before interpretation. Add cross-version rejection cases, rerun affected proofs and publish migration examples. Keep the previous adapter until its documented retirement. Roll back by selecting the prior artifact and manifest together.

Resolve apparent contradictions by recording both normative references, isolating the case and requesting review. Do not silently accept a wider shape, edit upstream bytes or adopt the moving draft in CI.
