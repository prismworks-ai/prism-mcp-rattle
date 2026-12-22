# Validate JSON with Draft 2020-12

Use `schema::Schema` to compile once and check many instances. The catalog and client use the same Rattle implementation. No validator service, npm dependency or URI retrieval is involved.

```rust
use crate::schema::Schema;

let schema = Schema::compile(r#"{"multipleOf":0.01}"#).unwrap();
assert_eq!(schema.validate_json("1.23"), Ok(true));
assert_eq!(schema.validate_json("1.23000000000000000001"), Ok(false));
```

`Ok(false)` means the instance failed an assertion. Treat `Err` as a failed check too. `catalog::SchemaError` distinguishes malformed inputs, unsupported features and exhausted limits. Negation and branch selection cannot turn an evaluation limit into success. The [executable examples](../src/schema_tests.rt) include these cases. No value is coerced or inserted.

## Designing a tool

Tool inputs require a schema object with an explicit `"type":"object"`. Additional keys are allowed by default. To close an object assembled from multiple successful branches, put `unevaluatedProperties` beside the composition. Use `additionalProperties` for members outside the adjacent `properties` and `patternProperties`.

```json
{
  "type": "object",
  "$defs": {"price": {"type": "number", "multipleOf": 0.05}},
  "allOf": [{
    "properties": {
      "lines": {
        "type": "array",
        "prefixItems": [{
          "type": "object",
          "properties": {"cost": {"$ref": "#/$defs/price"}},
          "required": ["cost"]
        }],
        "items": {"type": "null"}
      }
    }
  }],
  "required": ["lines"],
  "unevaluatedProperties": false
}
```

The [catalog test](../src/catalog_tests.rt) accepts `{"lines":[{"cost":1.25},null]}`, preserves the nested value in the handler and checks the output. A cost of `1.24` fails before invocation. This example allows an empty array. Add `minItems` if you require a first line.

Output schemas are JSON objects under the [pinned MCP reference](schema/schema.ts). The server handler returns a `Record` and its schema must accept that object. The client can validate any JSON result described by the output schema. Standalone validation also accepts boolean schemas. Schema validity grants no permission to invoke a tool.

## References and dialect

Omit `$schema` or declare `https://json-schema.org/draft/2020-12/schema` at a resource root. The [compiler](../src/schema_rules.rt) indexes schema locations before resolving references. It supports `$defs`, `$id`, escaped JSON Pointer fragments, `$anchor`, `$ref`, `$dynamicAnchor` and `$dynamicRef`. Reference siblings apply. Dynamic references to dynamic anchors use the outermost matching active resource. Recursive evaluation must make progress within the depth budget.

For an SDK contract, embed every referenced resource in the schema. For a separate local check, pass an explicit JSON object of absolute retrieval URIs to schemas.

```rust
let local = Schema::with_resources(r#"{"$ref":"urn:price"}"#, r#"{"urn:price":{"minimum":0}}"#).unwrap();
assert_eq!(local.validate_json("-1e-9999"), Ok(false));
```

Use stable, consistently spelled identifiers. The [resolver](../src/schema_uri.rt) handles hierarchical path merging, dot segments, queries and percent-decoded fragments. It is a local lookup mechanism with no general URI validation or equivalence normalization. Duplicate identities, absent targets, unsupported dialects and references into arbitrary instance data fail compilation. URI strings never trigger disk or network access.

## Supported assertions

| Area | Behavior |
| --- | --- |
| Values | Boolean schemas, `type` including unions, `enum` and `const`. Object equality ignores member order. Array order matters. |
| Numbers | Inclusive and exclusive bounds and positive `multipleOf` use [exact decimal arithmetic](../src/decimal.rt). `1`, `1.0` and `1e0` are integers and compare equally. Booleans are distinct. |
| Strings | Length counts Unicode scalar values. Patterns search unless anchored. No text normalization. |
| Objects | Properties, patterns, additional and unevaluated properties, property names, required and dependent fields, dependent schemas and property counts. |
| Arrays | Prefix and remaining items, counts, uniqueness, `contains` with minimum and maximum matches, and unevaluated items. |
| Composition | `allOf`, `anyOf`, `oneOf`, `not` and `if` with `then` or `else`. The [evaluator](../src/schema_eval.rt) merges annotations from all successful applicable branches at the same instance location before checking unevaluated members. |
| Metadata | Standard descriptive keywords and `$comment` are accepted. `format` and content keywords are annotations. There is no format enforcement, content decoding or annotation output API. |

The SDK rejects unknown keywords even where a general-purpose implementation could ignore them. Custom vocabularies, older drafts and legacy compatibility keywords are outside this profile. Compilation checks supported keyword shapes. It does not validate schemas against an arbitrary meta-schema.

The [pattern engine](../src/pattern.rt) uses bounded position sets. Supported syntax includes literals, dot, start and end anchors, literal classes and ranges with optional negation, top-level alternatives, `*`, `+`, `?` and counted repetition. Outside classes it supports ASCII digit and word escapes, ECMAScript whitespace, their complements, control letters and Unicode letter and decimal digit properties. The [generated tables](../src/unicode_classes.rt) use Unicode 16.0.0. Groups, lookaround, backreferences, shorthand classes inside brackets and other unsupported syntax fail compilation. This is a subset of ECMAScript regular expressions.

## Limits

| Scope | Limit |
| --- | --- |
| Each primary schema and separate resource map | 16 KiB and 64 KiB respectively, at most 1,024 schema nodes in total |
| Each `properties` map | 64 declared fields, names up to 128 UTF-8 bytes |
| Pattern, reference URI component and indexed path | 512, 2,048 and 4,096 bytes respectively |
| Parsed JSON | [1 MiB, 64 container levels, 16,384 values, 256 bytes per number](wire-decisions.md) |
| Exact arithmetic | Absolute explicit exponent up to 1,000,000 when a numeric operation needs it |
| Evaluation | 128 active schema applications and 8,000,000 work units per validation, including traversal, member tracking, matching and numeric work |

These bounds can reject valid inputs. They are implementation limits, with no wall-clock guarantee. Keep transport deadlines and process supervision. A handler output failure can follow a side effect.

## Reproduce the tests

Run `python3 tools/verify.py --example` in the [Docker setup](setup.md). Expect `Draft 2020-12: 1518 validation cases passed`. The checked-in [vectors](../tests/draft2020-12.jsonl) need no network access. The Rattle adapter receives schema, instance and local resources. The Python verifier retains the expected verdicts and rejects missing, extra or non-boolean answers.

The [upstream validation suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite/tree/5010d028b8ad1ae1cce4ee85e495730cd38f374a/validation) contributes 1,395 main cases compatible with 2020-12 and this dialect, plus 123 optional cases from `bignum`, `dynamicRef`, `ecmascript-regex`, `float-overflow` and `non-bmp-regex`. The main exclusions are 815 format assertion cases and seven custom vocabulary cases. Other optional files, proposals and annotation-output tests are outside this count. Passing these tests supplies executable evidence for the profile. Full dialect conformance and a validator proof remain open.

To reproduce the fixture from a clean local clone at the revision above, run `python3 tools/draft_cases.py /path/to/JSON-Schema-Test-Suite`. Review the [extractor](../tools/draft_cases.py), expected digest and [upstream license](../tests/JSON-Schema-Test-Suite-LICENSE) together. To regenerate the independent character tables use `python3 tools/unicode_classes.py` with Python reporting Unicode 16.0.0. Neither regeneration step is required for ordinary builds.

Specification references include [Draft 2020-12 Core](https://json-schema.org/draft/2020-12/json-schema-core) and [Validation](https://json-schema.org/draft/2020-12/json-schema-validation).
