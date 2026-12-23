# Implementation plan

**[Research pre-release · preview.16](preview.md) · 2026-12-23.** The client and server passed all scored scenarios on the dedicated [HTTP profiles](conformance.md). The [schema review](schema/README.md#reference-differences) accounts for all 41 differences between the pinned references. The wire contract remains provisional. [API stability](stability.md), production use and publication are separate decisions.

## Next priorities

| Order | Work | Acceptance check |
| --- | --- | --- |
| 1 | Investigate the unscored `json-schema-2020-12` and `http-custom-header-server-validation` probes. | Separate missing fixture capabilities from wire defects. Add a minimal regression test for each supported behavior and document any exclusions. |
| 2 | Evaluate the nine unscored Tasks scenarios against the [optional Tasks profile](compatibility.md#defer-a-tool). | Record applicability and results per scenario. Keep Tasks disabled by default and report them separately from the core scores. |

Repeat the [shared and isolated server runs](conformance.md#what-the-server-runner-checks) and [client checks](conformance.md#run-the-client-scenarios) after fixes. Compare warnings, skips and unscored results as well as pass counts. The [stability review](stability.md#external-conformance-results) records the current baseline.

## Completed retry review · preview.16

Reproduced both warnings against preview.15. Both probes send answers without an issued handle. The server now asks for missing input again. It ignores unrelated fields on a valid retry and discards unsolicited answers. The [negative and positive controls](conformance.md#input-retry-controls) check state rotation, tampering, replay, bounded attempts and handler entries. One warning remains because the extra-key probe expects completion with no prior challenge. Revisit it if the referee starts the scenario with a real challenge. Keep authorization bound to single-use state.

## P0 · Toolchain and independent reproduction

| ID | Change to deliver | Acceptance test |
| --- | --- | --- |
| P0.1 | Record upstream Rattle revision, bootstrap inputs, architecture check, access to an isolated Linux builder and cold build resources. | Clean build logs include revision, CPU flags, peak memory, disk and time. An unsupported host stops with actionable guidance. |
| P0.2 | Build one standalone checked Rattle function and one deliberately failing mutation. Preserve the checker invocation and output. | Both results reproduce on a second clean run. A missing checker, stale cache or unproved build fails the gate. |
| P0.3 | Implement the pure stock decision over a decoded record, immutable catalog key and explicit allow/deny decision. Specify V1 in [verification](verification.md). | Prove the implication for all modeled values. Exhibit one valid input that returns the approved pair and one denial that returns `None`. Removing any guard must break the corresponding check. |
| P0.4 | Compare local JSON and framing candidates for compiler compatibility, ID fidelity, budgets, license, errors and build reproducibility. | Record a selection or a scoped replacement. No silent precision loss, unchecked schema keywords or unreviewed proof assumptions. |
| P0.5 | Give a second contributor only the public checkout and the clean build guide. | Reproduce P0.2–3, record effort and limitations. Decide if the implementation is sustainable. |

### Progress on 2026-12-23

- P0.1 has a working local OrbStack toolchain. Independent native bootstrap measurements and Bazel target checks remain open.
- P0.2 passed twice on the local prebuilt path. The six mutations of `permits_stock` failed at the intended return contract. They are included in the P0.3 total. Keep that check required for every change to the predicate.
- P0.3 passed locally for the one-slot decoded model. V1 checks the original key, exact SKU and host grant. The suite covers 17 mutations across both functions. A positive witness exercises admission. Handler entry belongs to P2.
- P0.4 selected a [bounded internal framer and scoped JSON replacement](wire-decisions.md) after reviewing three fixed revisions. The reader and codec now run together on synthetic byte streams.
- P0.5 needs a second contributor. Repeat the [public quickstart](setup.md), compare the evidence and record any setup failures.

Recheck the [P1 behavior table](protocol.md#implemented-wire-checks) and [schema decisions](schema/README.md#reference-differences) whenever a reference changes. The [HTTP conformance runners](conformance.md) exercise 37 scored server scenarios and 32 scored client scenarios, including 25 with synthetic authorization. Preserve the refusal checks and review skipped probes on each pin change. Keep remote hosting qualification separate from the local P6 checks. The [first public preview](preview.md) ships under [Apache-2.0](../LICENSE) with [third-party notices](../NOTICE.md). The native builder and independent reproduction gates remain open before declaring P0 complete.

Every new public export needs source documentation, a checked or explicitly pending scope and a runnable example. Extend [the generator inventory](../tools/api_docs.py) and coverage tests alongside new exports. Use the [tooling guide](tooling.md) for the packaging decisions.

## Delivery sequence

### P1 · Wire foundation — requires P0

- **P1.1 · Initial generation tested.** The [inventory](schema/README.md) covers 155 types, 21 method names and eight error codes. The P1 build originally emitted discovery and tool descriptors. The generated inventory now covers nine synchronous requests and `subscriptions/listen`. Generated payload types, codecs and contract signatures remain future work.
- **P1.2 · Prototype tested.** The [bounded JSON codec and classifier](wire-decisions.md) passed 72 synthetic cases, including all seven fixture pairs. Invalid UTF-8 and line limits have separate tests. Broader malformed-input testing and memory measurements remain open.
- **P1.3 · Prototype tested.** The [protocol probe](protocol.md#implemented-wire-checks) now passes 220 cases for metadata, revision selection, typed ID matching, results, error mapping, trace IDs and admission. It uses a synthetic caller, a fixed catalog and a supplied peer response. P2.2 adds server dispatch. P3.1 adds client-side correlation across pending requests.

Clean regeneration matched and all seven pairs round-tripped. Negative cases include host denial, malformed metadata, escaped duplicate keys and SKU substitution. Preview.15 adds 80 alignment probes to the earlier 140 cases. All 41 structural differences have [reviewed field decisions](schema/README.md#reference-differences) and automated checks. Freezing the wire contract remains open, including compatibility review of the remaining conformance findings.

### P2 · Tools-only server preview, v0.1 — requires P1 and V1

- **P2.1 · Implemented and tested locally.** The [catalog](catalog.md) freezes typed registrations, compiles input and output contracts and rejects unsupported features. The host authorizes the validated candidate against that snapshot. The tutorial consumes a single-use permit and checks the output. The compiler rejects permit reuse. V1 still covers only the sample decision.
- **P2.2 · Implemented and tested locally.** The [driver](server.md) supports in-memory and stdio dispatch, discovery, filtered listing, invocation, progress, cooperative cancellation, deadlines and shutdown. The process suite now passes 22 scenarios plus truncated EOF rejection. Test handlers report entry independently on stderr.
- **P2.3 · Implemented and tested locally.** [Official TypeScript client 2.6.0](peer.md) passed direct and discovery-first sessions for 2026-07-28. Both tools use identical schemas. Each session checks three successful calls, two denials and two invalid inputs against independent handler markers. Seven additional raw-frame scenarios cover these paths without client validation.
- **P2.4 · Research preview.** The [packager](preview.md) creates versioned source and Linux amd64 archives. It requires matching verification and peer reports, rebuilds the executable, runs the isolated tutorial and includes evidence, limitations, dependency records, notices and checksums. Repeat the [release checks](operations.md#ci-and-release-controls) for each candidate.

Exit when a fresh process produces the expected cases and counts, a real peer completes a call, and the exact checked decision is used by the driver. No general schema conformance claim at this milestone.

### P3 · Client and developer kit — requires P2

- **P3.1 · Implemented and tested locally.** The [Rattle client](client.md) supports direct and discovered contracts, eight outstanding requests, per-ID output validation, typed errors, progress, cancellation and deadlines. Six supervised stdio scenarios cover round trips and process cleanup. The host owns subprocesses.
- **P3.2 · Implemented and tested locally.** [Official TypeScript SDK 2.6.0](peer.md) client and server fixtures passed both stdio modes. The trace comparison checks request order, outcomes, actual handler entries and the local versus remote rejection of numeric SKUs. The modern serving entry and result tag are covered by [regression cases](peer.md#regression-cases).
- **P3.3 · Implemented and tested locally.** [The developer kit](developer-experience.md#build-a-local-app) scaffolds a standalone stock app with a diagnostic, public in-memory assertions, a local dry run and one definition per stock tool. The [rehearsal](../tools/onboarding.py) checks one and two tools with both clients. Independent onboarding and additional schema shapes remain open.

Exit when concurrent calls cannot cross-correlate, late results cannot reopen completed operations and a new tool requires one definition. Record proof coverage separately for each path.

### P4 · Complete primitive support — requires P3

- **P4.1 · Implemented and tested locally.** [Draft 2020-12](json-schema.md) supports local and dynamic references, recursion, composition, evaluated members, exact numbers and bounded patterns. The pinned offline gate checks 1,518 official validation cases. The guide lists profile limits, unsupported features and exclusions. Full conformance and V3 remain open.
- **P4.2 · Implemented and tested locally.** [Synchronous primitives](primitives.md) include all five content kinds, resource lists, scalar URI templates, authorized reads, prompt lists and rendering, and completion for both reference types. The in-memory and stdio tests check policy and output limits. The [TypeScript peer matrix](peer.md) covers both roles. Server template matching uses a reversible subset.
- **P4.3 · Implemented and tested locally.** [Paging and private caching](pagination.md) cover deterministic ordering, driver-owned cursors, per-page scope and freshness, explicit refresh, notification invalidation and stale replies. The peer suite exercises two tool pages in both directions. The other list methods have in-memory page tests. [V2–V4](verification.md) remain open.

Exit with all synchronous primitive pairs covered by positive and negative peer cases. Unsupported required schema semantics keep full support pending.

### P5 · Interactions — requires P4

**Implemented and tested locally for in-memory and stdio drivers.** [Interactions](interactions.md) include opt-in forms and allowlisted HTTPS challenges, explicit decisions, state-only retries, expiring single-use state, filtered subscriptions, graceful close, explicit resubscription and bounded output. The [stress suite](../src/interaction_tests.rt) exercises swapped state, changed identity, expired grants, revocation and repeated teardown. The supervised test requires one handler entry after two input rounds. The host owns the UI, external identity verification and transport replacement. The [official SDK interaction fixture](peer.md#check-interactions-against-a-packaged-server) covers the Rattle server. The [client referee](conformance.md#run-the-client-scenarios) checks state handling on loopback. V5, independent reproduction and external hosting remain open.

### P6 · Remote research profile — requires P3, P4 and P5 for parity

**Implemented and tested on loopback.** The [optional HTTP host](remote.md) connects both Rattle roles using POST, JSON, SSE, validated mirrors, Origin checks and disconnect cancellation. The protected example uses TLS, pinned discovery, a pre-registered client, PKCE and access token validation. The [local drills](../tools/remote/__main__.py) check saturation, worker-pool failover and stock restart. Two official peers exercise separate HTTP paths. The current evidence covers a single host. Independent reproduction, external identity providers, distributed failover, sustained load and production hosting remain open.

### P7 · Optional compatibility — requires relevant P5 and P6 features

Implemented and exercised locally. The [compatibility guide](compatibility.md) covers the Rattle registry and standalone labels descriptor, opt-in roots, sampling and logging, durable polling Tasks on protected loopback HTTP and a separate 2025-11-25 tools adapter over stdio. The default driver advertises and dispatches none of these features. The [pins](../tools/compat/pins.json) and [checks](verification.md) are separate from the stock proof. Legacy HTTP, distributed scheduling and independent Tasks interoperability remain unqualified.

### P8 · Stable API decision — requires P6 and evidence for all advertised features

**Reviewed on 2026-12-23. Stability deferred.** The [coverage matrix, migration and maintenance policy](stability.md) track 21 wire names and 102 public declarations. Earlier builds matched across two local Docker engines on the same host. Previews .15 and .16 were checked on OrbStack. The bounded load and executable rollback drill passed. The original stock HTTP demo failed the external server requirements. The dedicated synthetic profile now has separate [results and limits](stability.md#external-conformance-results). The client runner passed all scored scenarios on the packaged loopback profile. Optional scenarios, an independent builder and proof review, supported-host qualification and sustained load and upgrade drills remain open. Production and release decisions are separate.

### P9 · Public research preview

The [changelog](../CHANGELOG.md), [contributor guide](../CONTRIBUTING.md), [security policy](../SECURITY.md) and [code of conduct](../CODE_OF_CONDUCT.md) accompany the first public preview. The repository includes issue forms, pull request guidance and automated checks. The [next priorities](#next-priorities) track remaining work after preview.16. Follow the [release controls](operations.md#ci-and-release-controls) before publishing another version.

## Definition of done for every change

Update this plan and the affected user guides in the same change as the feature. Check that the [README](../README.md) describes what runs today, [protocol coverage](protocol.md) reflects actual support and [verification notes](verification.md) distinguish executable tests from checked contracts. For public API changes, run the [documentation checks](tooling.md) and regenerate the reference.

Include a rule reference, minimal success and rejection cases, compatibility impact, proof impact, safe diagnostics, resource bounds and a tested example when public behavior changes. Changes to the driver must cover cancellation and cleanup. A contributor should be able to remove the feature or revert to the previous artifact without invalidating stored state. Add a migration when that is impossible.
