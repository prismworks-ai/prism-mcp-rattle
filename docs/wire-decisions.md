# Choosing the JSON and stdio boundaries

**P0.4 and P1.2 · 2026-12-21** · The prototype uses an internal [bounded line reader](../src/framing.rt) and [JSON codec](../src/json.rt). Keep dependencies out of the protocol core until they pass the checks below. This choice adds parser maintenance work. Revisit it if a compatible library passes the same cases.

## Candidate review

This is a source review of fixed revisions. We did not build the three third-party projects, import their code or adopt their proof assumptions. The build notes identify integration risks. The local reader, codec and classifier ran with the [pinned compiler](../toolchain.json).

| Candidate and repository license file | What fits | Why we passed |
| --- | --- | --- |
| PraxisGrove rattle-json [3ffe9ab, Apache-2.0](https://github.com/PraxisGrove/rattle-json/blob/3ffe9abe8a873c7fc91ae32c762e2fafde549677/LICENSE) | A [Rattle parser](https://github.com/PraxisGrove/rattle-json/blob/3ffe9abe8a873c7fc91ae32c762e2fafde549677/src/parser.rt) with error categories, positions for some failures, depth limit 128 and signed and unsigned 64-bit integers | Object parsing calls [insert](https://github.com/PraxisGrove/rattle-json/blob/3ffe9abe8a873c7fc91ae32c762e2fafde549677/src/value.rt#L71-L81), which replaces an existing value. A later admission check cannot recover duplicates. Larger integers can fall back to floating point. Its [build](https://github.com/PraxisGrove/rattle-json/blob/3ffe9abe8a873c7fc91ae32c762e2fafde549677/BUILD.bazel) disables proofs and [module](https://github.com/PraxisGrove/rattle-json/blob/3ffe9abe8a873c7fc91ae32c762e2fafde549677/MODULE.bazel) refers to a local checkout. |
| PraxisGrove rattle-mcp [5d9e721, Apache-2.0](https://github.com/PraxisGrove/rattle-mcp/blob/5d9e7214024f34be097d584b5f189d29c4cd5a4b/LICENSE) | [Rattle framing and routing](https://github.com/PraxisGrove/rattle-mcp/blob/5d9e7214024f34be097d584b5f189d29c4cd5a4b/src/lib.rt) including newline-delimited input and explicit parse errors | The [framer](https://github.com/PraxisGrove/rattle-mcp/blob/5d9e7214024f34be097d584b5f189d29c4cd5a4b/src/lib.rt#L537-L595) appends the entire chunk before finding a delimiter and also accepts Content-Length. Numeric IDs pass through signed 64-bit conversion. The [build](https://github.com/PraxisGrove/rattle-mcp/blob/5d9e7214024f34be097d584b5f189d29c4cd5a4b/BUILD.bazel) disables proofs and depends on rattle-json. |
| Open Rattle stack/json [4051df1, Apache-2.0 repository license](https://github.com/openrattleorg/rattle/blob/4051df11bb6400eeb2a46560bb71642fcda6b6b4/LICENSE) | [Documented](https://github.com/openrattleorg/rattle/blob/4051df11bb6400eeb2a46560bb71642fcda6b6b4/stack/json/README.md) rejection of duplicate keys, depth limit 128 and ordered objects | Its [Rust dialect source](https://github.com/openrattleorg/rattle/blob/4051df11bb6400eeb2a46560bb71642fcda6b6b4/stack/json/src/lib.rs) exposes refusal errors but represents every number as `f64`. Two distinct integer tokens such as `9007199254740992` and `9007199254740993` can become indistinguishable. Integration from this separate stack into our proved build is untested. |

## What runs today

A private `Lines` instance belongs to one input stream. Feed bytes in order from bounded reads. Handle each returned line before pushing another byte. Call `finish` on EOF. An error closes this reader permanently. The future driver must close the stream and report the error locally without echoing peer content. A new connection gets a new reader.

- Accept LF or CRLF, with a maximum of 1,048,576 payload bytes excluding the delimiter. Remember a pending CR with one flag. Never append the first excess byte.
- Transfer the completed byte buffer into a UTF-8 string. Reject malformed UTF-8, bare CR, empty lines and incomplete final lines. Whitespace-only payloads still need JSON validation.
- Work is linear in bytes read. The reader retains at most one line. Caller buffers, decoded values, queued lines, allocator overhead and timeouts need separate budgets.
- The [demo](../src/main.rt) exercises every split of two sample lines, including a multibyte character and CRLF, terminal errors and both sides of the byte limit. Run `python3 tools/verify.py --example` and look for `framing: ok`. This is an executable test. Framing has no checked theorem.

## JSON and envelope tests

Run `python3 tools/verify.py --example`. The [probe](../src/probe.rt) reads 4 KiB chunks of synthetic stdin and prints observations for [the Python test runner](../tools/wire_cases.py). Its output includes the message itself. Use synthetic data only. This test executable cannot serve MCP clients.

The probe covers 72 cases. It processes each request and expected response in the seven fixtures as a separate input. It never generates a response to a request. Python independently decodes the re-encoded values and checks object order, text, number spelling and JSON types. Malformed cases check the diagnostic category and zero-based detection offset in bytes. The byte position can be at end of input.

| Bound | Behavior |
| --- | --- |
| 1 MiB per message | Shared by framing and direct JSON input. This also limits the source bytes for strings. |
| 64 nested containers | Reject the 65th object or array before descending. |
| 16,384 values per message | Count the root, containers and their values. Object keys are bounded by member count and input size. |
| 256 bytes per number | Store the validated token by borrowing the input. Preserve signs, fraction digits, exponent case and large integers. |

The reader decodes Unicode escapes, validates surrogate pairs and tracks decoded keys per object in an ordered set. A repeated decoded key fails before reading its value. The parser retains member order and distinguishes null from a missing field. Allocation overhead and peak memory still need measurement.

The [classifier](../src/envelope.rt) distinguishes requests, notifications, results, errors, invalid shapes and unsupported arrays. A missing ID on a method indicates a notification. Explicit null is rejected. A number is recognized structurally without deciding whether it is an acceptable correlation ID. The classifier itself does not validate method parameters, version metadata or result payloads. The [protocol layer](protocol.md#implemented-wire-checks) performs those checks separately.

## Protocol probe

The verifier also runs the executable with `--protocol` on a second synthetic corpus. The two probes use separate processes. `--probe` tests lossless JSON handling, while `--protocol` exercises the rules that can reject a structurally valid JSON message.

- A request line tests preparation and error serialization. The test protocol uses `C` followed by tab-separated request and reply JSON to exercise client interpretation.
- The `A` and `D` test prefixes select an out-of-band allow or deny decision. Only the test harness accepts these controls. Never expose the probe as a transport. The allow case grants only catalog key `7` and SKU `A17`.
- The [adapter](../src/probe.rt) passes decoded arguments to the [catalog](catalog.md). The synthetic policy checks the validated fields with [`decide_stock`](../src/stock.rt). The valid fixture must obtain a permit, which the probe drops. Unknown tools, denied grants, extra or non-string fields and substitutions must fail. Duplicate decoded keys and unsupported versions fail earlier.
- The [independent expectations](../tools/protocol_cases.py) check trace sequence, rule, field path and whether a reply is present. For constructed replies, object field order is immaterial, duplicate keys fail and exact number tokens are compared. The lossless JSON probe still checks original object order.

These tests cover individual exchanges. They do not establish a theorem over wire input, actual handler entry, concurrent operation or full conformance.

## Acceptance criteria for the codec and future drivers

1. Consume exactly one JSON value. Reject trailing input, invalid escapes, lone surrogates, leading zeroes and malformed exponents. Report a stable category and byte offset without input text.
2. Reject repeated decoded keys before inserting into any map, including `"sku"` paired with `"\u0073ku"`. Require explicit depth, token, string and aggregate allocation budgets. Test depth 64 and 65 and wide objects. Avoid a linear scan for every key in a large object.
3. Keep [request IDs](schema/schema.ts) as distinct strings or validated numeric tokens. Preserve exact spelling through reply encoding. Define numeric equality for correlation separately and reject unsupported cases explicitly before routing. Test `"3"`, `3`, adjacent integers past 2⁵³, signed and unsigned boundaries, exponents, null and omission. A host limit must never silently round or change a type.
4. Classify envelopes after decoding. Keep JSON syntax errors separate from unsupported batches, invalid requests and tool input errors. Exercise the [seven fixtures](examples/stock.json), differential tests and generated malformed inputs. Validate emitted JSON with an independent decoder.
5. Before adoption, pin the exact build inputs and license records, reproduce a clean build and document which code has checked contracts. Pin the build-time TypeScript parser [separately](schema/README.md). It never parses peer messages.
