# Verification, threats and evidence

**V1 checked locally · 2026-12-22** · This result covers the decoded stock decision inside the example crate. The [server suite](server.md#verify-handler-entry) separately observes handler entry over stdio. The [peer suite](peer.md) checks both directions locally with the pinned official TypeScript SDK.

## V1 · A successful decision preserves the approved candidate

[`stock::decide_stock`](../src/stock.rt) accepts a single immutable catalog slot, a decoded tool name, a list of argument fields and a trusted host grant. `None` in the catalog means absent. Each field contains either a borrowed string or a marker for any non-string JSON value. The list must retain every property. A missing grant means denial. A grant contains the authorized key and SKU.

The checked implication, written here in pseudocode, applies to every input in that model.

```text
decide_stock(catalog, name, arguments, grant) = Some((key, value))
    implies
        catalog = Some(key)
    and name = "stock.lookup"
    and arguments = [("sku", Some(value))]
    and 1 <= UnicodeScalarCount(value) <= 32
    and grant = Some((key, value))    // byte-for-byte text equality
```

The contract spells the tool and field names as UTF-8 bytes. It relates the output directly to the original fields and grant. It does not call the decision logic to define success. The implementation rejects SKUs longer than 128 bytes before counting, since 32 Unicode scalars need at most 128 bytes. The [AnTT proofs](../proofs/Lib.antt) connect character counting and equal string comparisons to the contract. The stock module explicitly uses the Rattle dialect.

**What this establishes.** On success, the slot exists, the name matches, the only field is a string SKU of the required length and both the key and returned text match the host grant. The implication allows rejection. The [executable witness](../src/main.rt) separately requires success for key `7` and `A17`, preventing an implementation that always rejects from passing the suite. Other assertions cover denial, missing tools, wrong types, duplicate fields, extra fields, substituted grants, Unicode boundaries, distinct normalization forms and the largest key.

**Assumptions.** The caller supplies a faithful decoded field list, a frozen slot for this one tool and the correct grant for the current caller and request. V1 has no model of JSON parsing, principal identity, grant issuance, freshness, catalog epochs, handler execution, other tools, results or external effects. It does not establish acceptance of every valid request. The [wire probe](wire-decisions.md) tests framing, decoding, classification and re-encoding. It has no corresponding theorem. The [protocol probe](protocol.md#implemented-wire-checks) passes selected decoded calls and synthetic grants into the checked function. This integration has executable tests only. The generated descriptors have separate executable assertions.

## V1a · Predicate over supplied facts

[`permits_stock`](../src/stock.rt) returns true exactly when registration and permission are true, there is one field, the string flag is true and the supplied scalar count is between 1 and 32 inclusive. In the decision, matching the field first establishes that its value is a string. The field-name comparison supplies the remaining check. The helper alone relies on its caller to provide truthful facts.

## JSON Schema checks

Both verification modes run [1,518 official validation cases](json-schema.md#reproduce-the-tests) in the same Rattle executable as the drivers. The fixture, extractor, Unicode tables, generator and upstream test notice are included in the verification input hashes. The adapter sends one boolean per case. The [direct checks](../src/schema_tests.rt) additionally exercise non-progressing recursion under negation, exact numeric comparisons, duplicate identifiers, blocked references and invalid typed number tokens. The catalog checks nested record round trips and the client checks array results. This work supplies test evidence for the declared profile. V3 remains open.

## Catalog checks

The [catalog tests](../src/catalog_tests.rt) use a second tool, panic sentinels for unexpected calls, changed snapshots, stale ticks and invalid outputs. The [tutorial](../src/catalog_demo.rt) asserts the handler received the approved SKU and principal and returned the expected units. The full runner adds a second invocation to an in-memory copy and requires a moved-value error at that line referencing the first call. This tests compiler enforcement for one permit. A new preparation can issue another permit for the same operation. V2 and V3 remain open.

## Developer kit checks

The [public assertion helper](../src/testing.rt) runs through the server driver in memory. The [compiled examples](../src/server_demo.rt) check success, a corrective tool error and a protocol denial. A separate [clean onboarding run](../tools/onboarding.py) verifies handler keys and attempt numbers at entry, exercises both clients, checks dry-run decisions and verifies that a newly unsupported schema fails even when a previous executable is cached. The helper can execute real handlers. The explainer has no permit or invocation step.

The P3.3 rehearsal on 2026-12-21 in a clean public-only copy on the same Apple Silicon OrbStack host used a cached compiler image, a path containing spaces and `umask 077`. The diagnostic took 16.99 seconds. Scaffolding through the first passing in-memory run took another 50.17 seconds. The complete `--with-peer` run took about 118 seconds. The first SDK build attempt hit the compiler timeout during concurrent builds. A retry with fewer concurrent builds matched the original hash. These timings describe one prepared host. Independent contributor reproduction remains open.

The starter builds its own executable from a vendored SDK snapshot. The application-specific tool definitions, handler and pure local policy are outside V1. Review obligations printed by `dev.py inspect` are prompts for human review. The SDK proof and peer reports identify the main SDK executable only.

## Synchronous primitive checks

The [executable examples](../src/primitive_demo.rt) include service-only discovery, all six request methods, reversed replies, duplicate arguments and definitions, filtered lists, invalid cursors, expired grants, ambiguous routes, wrong answer variants, mismatched read URIs, cancellation, malformed media, annotation bounds and rich tool output. The [paired stdio supervisor](../tools/client_cases.py) requires exactly five extra handler markers for eleven requests. The [peer matrix](peer.md#additional-synchronous-operations) checks the same operations in both directions with the official TypeScript SDK. These are executable checks. The V1 theorem does not extend to registry admission, URI interpretation, content or dispatch.

## Pagination and cache checks

The [stateful suite](../src/paging_tests.rt) walks two pages for each list, injects a changed grant, swaps methods and drivers, expires a cursor and tests an empty peer token. It checks private cache separation, URI keys, eviction, exact freshness boundaries, invalidated in-flight work, page scope changes, duplicate entries and loops. The [stdio comparison](peer.md) requires two tool pages in each discovery-first direction. The [server](../src/server.rt) binds queued results to the current generation. The [client](../src/client.rt) retires IDs before updating its cache. These are implementation and test links for V2 and V4. The per-page [contract compiler](../src/schema.rt) still has the V3 limitations above. No new proof claim follows from these checks.

## Stability review

The [2026-12-23 review](stability.md) includes both external HTTP suites, local compiler reproduction, a bounded HTTP load and rollback drill and a public API comparison against preview.9. `python3 tools/stability.py --evidence` checks four local reports against the current source, runtime digest and preview archives. The [external HTTP suites](conformance.md) run separately. Inspect `build/server-conformance.json` for shared and isolated results and `build/client-conformance.json` for the 32 individual outcomes. Neither report is part of the four-report check. The client runner also requires the expected process outcome, including seven intentional refusals. See the [client controls](../tools/referee/test_client.py) for negative tests.

## Compatibility checks

The [Rattle suite](../src/extension_tests.rt) checks registration, negotiation, dispatch, roots, sampling and logs. It includes a linked labels descriptor, invalid dependencies, unauthorized keys and invalidation. The [compatibility command](compatibility.md#run-the-checks) adds three separate stdio modes including the stock negative control. The full command runs [four legacy tests](../tools/compat/test_legacy.py), [sixteen Tasks tests](../tools/compat/test_tasks.py) and six live checks. The protected run reopens the SQLite database and checks approval, execution, polling and cancellation. The [TypeScript peers](../tools/peer/legacy.mjs) exercise legacy tools in both directions. See `build/compat-evidence.json` for optional checks and pins. These tests extend neither V1 nor the independent peer evidence to task durability, third-party policy, HTTP downgrade or arbitrary extensions.

## HTTP checks

The [remote walkthrough](remote.md) runs fourteen boundary tests and a live exercise against the extracted binary. With `--peer` it records local evidence in `build/remote-evidence.json`. The [tests](../tools/remote/test_remote.py) check header collisions, sentinel values, safe integers, malformed messages, unrelated or incomplete responses, TLS trust, issuer, state, scope, audience and admission failures. The [server referee controls](../tools/test_conformance.py) separately exercise closing-worker races, cursor pressure, retained state, opt-in logs and report completeness. The protected example uses a temporary issuer. The overload drill checks two worker pools behind one listener. The [HTTP peers](peer.md#http-peers) independently exercise interaction handling and cancellation. This coverage adds no proof of the adapter, token handling, conformance or multi-host availability.

## Interaction checks

The [interaction suite](../src/interaction_tests.rt) exercises two prompted rounds, state-only retries, keyed answers, altered parameters, identity changes, expired grants, cancellation, rejection and replay. Thirty-two pairs of parallel requests swap handles across methods and try a different driver. Sixty-four fresh stream sessions require a new acknowledgement and check teardown. Additional cases cover overbroad acknowledgements, unaccepted changes, revocation, mistyped IDs and early events. The [writer tests](../src/stdio.rt) exercise output counts, byte limits and stall detection. The [process harness](../tools/server_cases.py) also holds a server output pipe open without reading and requires failure before the watchdog fires.

The [supervisor](../tools/client_cases.py) requires exactly one handler marker after a form and a synthetic URL decision, followed by subscription acknowledgement and graceful completion. This exercises the two Rattle roles over stdio. The separate TypeScript matrix still covers the synchronous operations. No browser, authorization service or third-party interaction implementation participates in the supervised test. A separate [official client smoke test](peer.md#check-interactions-against-a-packaged-server) targets the packaged server outside the peer report. These are executable checks. V5 remains open.

## Server execution checks

The [driver example](../src/server_demo.rt) exercises queue saturation, typed request and progress-token collisions, invalid handler output, business errors, hidden malformed inputs, cancellation before entry, expiry and shutdown. [The process harness](../tools/server_cases.py) checks 22 scenarios plus a valid call truncated before its final newline. In observed modes the test handler writes a fixed stderr marker at entry. A separate run checks protocol-only stdout from the plain server. A waiting handler polls the stop signal. The harness observes entry before sending cancellation and requires a stop marker and no terminal reply for that call. No peer library participates. These results do not prove driver ordering or at-most-once delivery.

## Client execution checks

The [in-memory tests](../src/client_tests.rt) reverse replies between incompatible contracts, inject wrong-type and retired IDs, reject malformed or unsupported definitions and outputs, enforce capacity and test expiry and cancellation. The [process suite](../tools/client_cases.py) runs six scenarios. The direct and discovered session checks stock and reservation entries on attempts 1 and 5. Cancellation and deadline sessions require another discovery on the same connection. The deadline run also requires a stop marker. Peer EOF must surface as transport failure with outstanding work. The final peer closes stdout, ignores termination and requires forced shutdown. The host waits for its exit.

Before pagination, a separate local capture checked 21 live messages against the pinned JSON Schema. Eleven came from the direct and discovered session, five from cancellation and five from expiry. Both interruption paths sent a cancellation notification followed by a discovery request. This was a one-time check outside the automated evidence report.

These checks use local Rattle peers and synthetic data. They do not prove the client, qualify a general subprocess manager or establish interoperability with an official server.

## Peer evidence

The optional [peer suite](peer.md) exercises the two-tool profile with `@modelcontextprotocol/client` 2.6.0. Each of two fresh sessions sends seven tool calls followed by eleven additional primitive requests. Three valid calls enter the intended handlers. Two denials and two invalid inputs produce no handler entries. The second policy allows a reservation lookup for `B42` while the stock decision denies it. Only the stock path uses V1. The companion raw-frame cases run independently of the TypeScript client. P3.2 reverses the roles with `@modelcontextprotocol/server` 2.6.0, again using a direct session and a discovery-first session. Both deliver the same three successful outputs and two protocol denials. The Rattle client rejects the numeric arguments before sending. The [comparison](../tools/peer_checks.py) requires those exact differences, the same handler entries and one executable digest across all four sessions. The [offline tests](../tools/test_tools.py) reject reordered, incomplete or inconsistent observations and a shared incorrect answer. This evidence applies to the tested SDK versions, revision and stdio profile.

## Reproducing the result

Run the [Docker quickstart](setup.md). The [runner](../tools/verify.py) uses `rattle-run --threads 2 --proved --name prism_mcp_rattle` with the [pinned image](../toolchain.json). It runs the full positive example and permit control, then compiles a stock-only entry point with the same stock module and proofs. This smaller harness must pass unchanged before the verifier compiles each mutation in a fresh isolated container. Six mutations target the helper. Eleven target the decision, including missing catalog entries, denial bypasses and substitutions of the returned key or SKU. Each must fail at the corresponding return proof. Timeouts, syntax errors and failed assertions do not qualify.

Preview.23 exercises the [protected FIFO scheduler](../tools/compat/fairness.py) with two slots. It holds one real response and releases the other slot one call at a time. Five newer tasks arrive while three older jobs wait. The store claims all ten eligible generations in order. Each enters the handler once. One cancellation and one credential-capped expiry at the exact deadline prevent two other calls. The controlled store clock advances 30 seconds, then 10 ms per step. The ten claims record 90,180 ms total wait and 30,020 ms maximum wait. These values test accounting with an injected clock. They do not estimate service latency.

The 98 Python tests include 54 Tasks tests. A separate one-worker test maintains a backlog across 40 arrivals and verifies all 45 claims. Other cases cover rollback, clock ties, concurrent claimants, approval order, owner isolation and worker failure. The Rattle proof is unchanged.

Local preview.22 adds a [protected overload drill](../tools/compat/overload.py) to the optional host. With two worker slots and five retained rows, three tasks stay queued and a sixth submission receives `-32000`. The host polls and cancels under load, holds capacity during cleanup, reuses one slot and leaves an interrupted claim untouched on replacement. Four workers exit with handler counts `0, 1, 1, 1`. The 88 Python tests include 44 Tasks tests. A twelve-run burst leaves ten unclaimed at generation zero. Separate tests check release after failures, blocked cleanup, a cancelled waiter, stale claims, shutdown and dispatch reservations. This is a local admission test without a throughput or latency guarantee.

Local preview.21 adds a [protected cancellation drill](../tools/compat/cancellation.py) using four packaged workers in order. The host cancels during startup, cancels an active handler, accepts a cancellation after completion and exits while the last handler is active. The entry counts are `0, 1, 1, 1` and the stop markers are `0, 1, 0, 1`. All four processes exit successfully. Reopening SQLite yields two cancelled tasks, one completed result and one running claim. [Twelve controlled tests](../tools/compat/test_tasks.py) force races at claim, startup, reply, commit and cleanup. The 78 Python tests include 34 Tasks tests and a check that the synthetic relay preserves an empty HTTP 401 after token expiry. These checks cover the optional Python host and leave the Rattle proof unchanged.

Local preview.20 adds a [restart drill](compatibility.md#recovery-and-expiry) to the optional Python host. Six fresh interpreters use the same protected loopback address and SQLite file. The third exits after the handler returns and the completion update runs, before commit. The supervisor retains the synthetic response over a private pipe. The next host sees a running claim and rejects a second claim. Explicit reconciliation records the response. Handler entries by host were `0, 0, 1, 0, 1, 0`. The injected store clock reaches both the original credential limit and the normal TTL. Four slots are available again. This measures process exit on local storage, with no power loss or distributed failover test.

The restart drill, 65 Python host, compatibility and referee tests (including 22 Tasks tests) and eight live Tasks client checks passed on Python 3.11 through 3.14. The Rattle inputs and executable match preview.18.

Local preview.19 reuses the verified preview.18 Rattle inputs and executable. Its [Tasks client peer](peer.md#tasks-client-interoperability) uses the official TypeScript server on loopback HTTPS. Run `python -m tools.task_peer` with the locked dependencies to regenerate `build/task-client-peer.json`. All eight live client checks and 59 Python host, compatibility and referee tests passed on Python 3.11 through 3.14. These checks cover an optional Python profile outside the stock proof.

The preview.18 executable has SHA-256 `0b74367f761e65f1a230aa9b2d41b7d1913ad41aaecc6671900aa6c001d9ce3f` on OrbStack. Packaging and HTTP checks used a separate Lima VM with Rosetta on the same Mac. The [optional Tasks suite](conformance.md#optional-tasks) checks the disabled core profile and 44 checks on nine fresh protected fixtures. The [storage tests](../tools/compat/test_tasks.py) include a restart between partial answers and a concurrent veto and an invalid batch that must leave every key outstanding. The [runner tests](../tools/test_conformance.py) cover challenge binding, replay, relay isolation and check accounting. The 54 Python host, compatibility and referee tests passed locally on Python 3.11 through 3.14. These runtime results leave the stock V1 proof unchanged.

The preview.17 executable has SHA-256 `4eedc8694677e7766e5c6c4e97fab3408ab93f8732732199a0f9ae5e3685f894` on OrbStack. [Two unscored HTTP probes](conformance.md#schema-and-custom-header-probes) exercise the synthetic tool catalog. Additional controls check handler entries for valid and invalid arguments and rejection of malformed headers before worker startup. These are execution checks. The V1 theorem and all 102 public declarations are unchanged.

Preview.16 produced executable SHA-256 `0ecee8a6f77df347420dc872fd67c9ae30f95fb69a932141ae9c06070c347635` on OrbStack. The verifier captures the example's stdout and stderr separately. It checks ordered stage results and requires exactly one handler marker, independent of how Docker delivers the two streams. The in-memory interaction test replaces a randomized answer key, checks that the gate issues a different key, attempts replay and answers the replacement challenge with an extra field. It then completes the URL round. The [HTTP controls](conformance.md#input-retry-controls) independently count actual entries on the packaged fixture. These are runtime tests. The proof still covers only the decoded stock decision.

Preview.15 produced executable SHA-256 `390b7b5a63beba7067f7e2a44c3219c72b803c9470b09469db581bba41b6e5ae` on OrbStack. The verifier checks the digests of both reference inputs. The 220 protocol probes include [80 schema alignment cases](../tools/protocol_cases.py). Native checks cover cache lifetime, sampling, form limits and typed answers. The [offline schema review](schema/README.md#reference-differences) separately checks all 41 locations and their named alternatives. The stock V1 proof scope is unchanged.

The preview.14 verifier produced executable SHA-256 `e762b9f785ff7adf0a09b1ecf6fb6d773e8061cadf550ed0b6188fbad6554104` on Apple Silicon using Docker in Lima with Rosetta. The preview.13 verifier produced executable SHA-256 `ed4fc355b26501f41ffdeabf9c829721c3176fb8294e64c6accb225a3fde9e2f` on OrbStack. The earlier preview.12 executable had a different digest. Its full build and a separate positive build on the same Apple Silicon host in a temporary Lima VM with Rosetta produced the same executable SHA-256, `1945c56e5ddaa99b41dedb76cdf8b13b90685e4dffed4385d9a5922706b43b86`. The second used a clean public-only copy under a path with spaces and a restrictive `umask 077`. Two clean schema regenerations also matched byte for byte. The ignored `build/evidence.json` records input hashes, compiler and image pins, executable hash, catalog checks, probe and stdio case counts, client scenario names and rejected mutations. The separate `build/peer.json` stores peer inputs, executable hashes, normalized outcomes and handler sequences in both directions. Regenerate the API page after verification. All reports are local snapshots. Independent reproduction and native Bazel checks remain open.

## Packaged evidence

The [preview builder](preview.md) snapshots the public source inputs and validates both live reports before compiling. The rebuilt bytes must match the verified executable and all four peer sessions. The runtime tutorial checks six stock exchanges under the pinned Alpine image. Both archives carry a separate `evidence/` snapshot with the reports, API page, source digests, dependency inventory and an index. The source digest identifies file contents independently of Git state. Packaging does not extend V1 or sign the reports. Confirm provenance and complete independent reproduction before public distribution.

## Evidence backlog

| ID | Claim to investigate | Evidence required beyond a model |
| --- | --- | --- |
| V1 | The stock decision only emits a matching, valid, permitted candidate | Checked locally with positive witness and 17 mutations. Independent reproduction pending. |
| V2 | Driver entry consumes exactly the admitted value and at most once per attempt | Private invocation path, checked transition invariant, swapped-target and cancellation race tests |
| V3 | Each supported schema plan admits only arguments satisfying its declared semantics | Per-keyword refinement and composition proofs. Separate unsupported and externally checked keywords. |
| V4 | Notification paths cannot emit replies and responses preserve typed request IDs | Checked reply constructors, codec properties, out-of-order and reconnect tests |
| V5 | Unaccepted filter events and foreign continuation state do not cross scopes | State transition model, shared-store assumptions, multi-tenant race and replay tests |

V2 through V5 are **planned**. Track implementation, tests, peer interoperability, conformance and proof status independently. A theorem checked only over an abstract model is labeled “model only.” A skipped test stays visible with reason, owner and review date.

## Threats and their boundaries

| Failure | Control | Demonstration |
| --- | --- | --- |
| Forged metadata or changed identity | Authenticate outside peer data. Bind policy, visibility and cache to the current principal. | Same message under two authenticated identities, including cache hits |
| Catalog swapped after validation | Freeze entries and retain the same epoch through invocation | Replace a name while an invocation is waiting |
| Malformed or expensive input | Bound framing, nesting, schema work, output and queues. Disable remote schema fetch. | Generated boundary cases terminate within instrumented budgets |
| Consent reused or state forged | Bind scope, action, principal, expiry and one-use redemption to host state | Concurrent retry and revoked access yield zero additional effects |
| Disconnect after execution | Record uncertain disposition, avoid silent replay, reconcile through the host | Drop the reply after handler entry |
| Observer leaks content or alters access | Redacted event types and bounded delivery separate from policy | Inject synthetic secrets, slow or failing observers |
| Trusted handler performs an inappropriate operation | Host permission checks and independent outcome observation | Demonstrate a successful protocol exchange with a wrong business outcome |

Treat schema descriptions, output, URLs and client-supplied instructions as untrusted content. The SDK cannot make an arbitrary plugin safe in process. Run evaluation with synthetic data and constrained external access.

## Trusted base and evidence record

Read the [Rattle threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) and [upstream warning](https://github.com/anthropics/rattle). Record compiler and AnTT revisions, bootstrap, front end, contracts, library assumptions, machine model, foreign code and build environment. Resource exhaustion, timing and real hardware behavior require separate evidence. An unproved build is ineligible for any checked claim.

For each report retain the following fields.

- **Identity** — source revision, artifact digest, compiler, dependency lock, schema digest, role, transport, runtime settings and feature flags.
- **Rule** — stable ID, normative section, theorem text, modeled domain, preconditions, exclusions and source locations.
- **Evidence** — checker invocation and result, mutation results, fixture IDs, independent handler observations, peer and harness versions, pass/fail/skip counts and links to sanitized logs.
- **Review** — named reviewer, known issues, date and invalidation triggers. Mark affected reports stale when source, schema, assumptions, toolchain or configuration changes.

Use the [MCP conformance suite](https://github.com/modelcontextprotocol/conformance) where its runner supports the actual transport and revision. Pin the runner, report applicability and never count a bridge or HTTP pass as a native stdio pass. Run a direct process harness for stdio. Preserve minimized failures as portable fixtures. Review the theorem statement and its connection to the executable independently of checker success.
