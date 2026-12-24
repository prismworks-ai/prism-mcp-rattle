# Changelog

## 0.1.0-preview.23 · 2026-12-23

This release includes the changes from local builds .17 through .22 below. Upgrading from .16 brings the [schema and header checks](docs/conformance.md#schema-and-custom-header-probes), stricter Base64 validation, [Tasks client polling](docs/compatibility.md#poll-a-task) and the optional protected Tasks host improvements. Use matching archives. Stop the old host and back up any existing Tasks database before opening it with this version.

- Add an optional [FIFO scheduler](docs/compatibility.md#schedule-the-oldest-ready-task) to the Python Tasks host. Select the oldest eligible generation and claim it in one SQLite transaction. Preserve manual scheduling.
- Add a queue table and triggers on first open. Keep the existing task row format. Final approval puts a task at the back of the ready queue.
- Report aggregate wait times and exercise arrival order and expiry with a slow worker on protected HTTP. The Rattle executable matches local preview.22. All 102 reviewed Rattle declarations are unchanged since preview.16.

## Local build · 0.1.0-preview.22

- [Limit deferred workers](docs/compatibility.md#worker-limits-and-overload) to four by default. Configure one to eight per Python Tasks host. Excess scheduling attempts leave the queued generation intact.
- Reserve dispatch capacity for polling and cancellation. Keep a worker slot until cleanup finishes. Stop admitting deferred work if a worker fails to close.
- Exercise overload, cancellation and replacement with packaged workers over protected loopback HTTP. The Rattle executable, SQLite format and protocol methods are unchanged.

## Local build · 0.1.0-preview.21

- Supervise deferred worker startup and execution together. A committed cancellation blocks late results. A committed result survives a later cancellation.
- Add [bounded shutdown](docs/compatibility.md#cancellation-and-shutdown) to the protected Python host. Stop new work, account for disconnected requests and wait for cleanup. Leave uncertain running claims for explicit reconciliation.
- Exercise four real workers over loopback HTTPS and add twelve controlled race and timeout tests. The Rattle executable, wire methods and SQLite format are unchanged.

## Local build · 0.1.0-preview.20

- Add [owner-scoped recovery](docs/compatibility.md#recovery-and-expiry) to the optional Python Tasks host. Check the observed generation when resuming queued work. Reject insufficient approvals after a policy change.
- Reclaim expired rows on database open and access, including interrupted claims. A fresh credential cannot extend a task's original lifetime.
- Exercise six protected hosts on one SQLite file. Interrupt completion before commit, reconcile the observed result without replay and verify all four slots become reusable. The storage format and Rattle executable are unchanged.

## Local build · 0.1.0-preview.19

- Add [bounded polling](docs/compatibility.md#poll-a-task) to the optional Python Tasks client. Follow server poll hints and leave input, retries and cancellation under host control.
- Reject unexpected task payloads and unsupported input requests. Accept both documented inline tool results and the tagged variant from the TypeScript server.
- Run [eight client checks](docs/peer.md#tasks-client-interoperability) against SDK 2.6.0 over loopback HTTPS. Keep this report separate from the server and core results. The Rattle executable is unchanged.

## Local build · 0.1.0-preview.18

- Run [nine optional Tasks scenarios](docs/conformance.md#optional-tasks) against a separate protected server. All 44 checks pass locally. Tasks remains disabled on the core profile.
- Support required tasks and atomic partial approvals in the [Python host](docs/compatibility.md#choose-the-task-policy). Retain unanswered keys across restarts. Ignore stale keys and reject malformed batches.
- Use matching archives. Drain multi-question jobs before downgrading. Allow 225 seconds for SDK compilation on emulated Linux amd64.

## Local build · 0.1.0-preview.17

- Register a Draft 2020-12 contact tool and a string header mirror on the synthetic HTTP profile. The [two unscored probes](docs/conformance.md#schema-and-custom-header-probes) now run against shared and isolated hosts. The official scenario counts are unchanged.
- Verify valid and invalid tool calls independently of listing. Require all expected checks, including repeated header check IDs, and preserve the two keyword IDs containing `$`.
- Reject noncanonical Base64 in [mirrored headers](docs/remote.md#custom-header-values) before worker dispatch across supported Python versions. Use matching source and runtime archives. The stock catalog and all 102 public declarations are unchanged.

## 0.1.0-preview.16 · 2026-12-23

- [Handle missing input](docs/interactions.md#retry-with-a-fresh-request-id) by issuing a replacement challenge after fresh admission. Discard incomplete batches and count attempts against the original limits.
- Ignore unrelated answer keys on a valid retry. A missing handle cannot authorize work. Invalid, altered and replayed handles still fail.
- Count handler entries in [HTTP regression tests](docs/conformance.md#input-retry-controls). The missing-input warning cleared. The extra-key scenario still warns because it supplies unsolicited answers and expects completion.
- Upgrade both archives together. All 102 reviewed public declarations are unchanged. Clients must handle a new challenge when an answer is missing.

## 0.1.0-preview.15 · 2026-12-23

This research pre-release includes the server and client work from local previews .13 and .14. Use [matching archives](docs/preview.md) and read the [migration notes](docs/stability.md#public-api-and-migration) before upgrading from preview.12.

- The synthetic HTTP profiles passed all 32 scored client and 37 scored server scenarios for MCP 2026-07-28. Two server warnings, skipped checks and unscored failures remain. See [coverage and limitations](docs/stability.md#external-conformance-results).
- Type-check the reference and build peer fixtures with TypeScript 7.1.2. Retain the 5.9.3 compiler API for the schema reader. Update the peer Node declarations to 26.6.12.

- Bundle both unchanged MCP 2026-07-28 references, check [all 41 differences](docs/schema/README.md#reference-differences) in CI and export a derived structural schema with `node tools/schema/compare.mjs --emit`.
- Accept exact integral count spellings for cache TTLs, resource sizes, completion totals and sampling budgets. Reject overflowing TTLs. The cache and wire decoder now use the same conversion. Numeric ID spelling and all 102 public declarations are unchanged.
- Add 80 protocol probes and native checks for form answers, bounds, caching and optional sampling. Keep unknown modern result tags invalid and preserve open stop reasons.

## Local candidate · 0.1.0-preview.14

- Run all 32 frozen [HTTP client scenarios](docs/conformance.md#run-the-client-scenarios) with the Rattle client and a test-only loopback host. Validate seven intentional authorization refusals independently of the referee exit code.
- Record separate client and server results, including skips and exclusions. Exercise metadata, tool calls, input retries, header mapping and offline schema handling. Keep authorization simulation separate from the protected TLS demo.
- Accept empty `contents` arrays in `resources/read` results. Reject missing or null contents and keep validating each returned URI.
- Bound client worker lifetimes, support a local Docker socket override in the stdio peer harness and retain all 102 public declarations. Use matching source and runtime versions.

## Local candidate · 0.1.0-preview.13

- Add a dedicated [MCP HTTP server fixture and runner](docs/conformance.md) for the frozen 2026-07-28 requirements, with shared and isolated runs. Keep the existing stock demo and peer catalog separate.
- Reclaim the oldest idle list cursor on worker pressure. Restart a stale listing after `-32602`. Never automatically repeat a tool call.
- Return the caller's validated URI for both missing and unauthorized resource reads. Keep error payloads private.
- Accept bounded optional root names and sampling stop reasons. Verify log thresholds on the HTTP adapter.
- Keep the 102 reviewed Rattle declarations unchanged. Stability remains open.

## 0.1.0-preview.12 · 2026-12-22

First public research preview. The target is MCP 2026-07-28. The [stability review](docs/stability.md) records the current limitations and migration notes.

- Build a typed Rattle client or server, register a tool and test admission in memory or over stdio.
- Inspect a checked stock decision and run 17 negative controls. Handler execution is tested separately.
- Exercise bounded JSON Schema validation, resources, prompts, completions, pagination, subscriptions and explicit input decisions.
- Try the optional Python loopback HTTP host, polling Tasks and a separate legacy stdio tools adapter.
- Compare public declarations, check evidence and rehearse executable rollback. The Rattle declarations and executable are unchanged from the prior local candidate.
- Add Apache-2.0 licensing for original work, contributor documentation, issue forms and automated project checks.

**Known limits.** The shared HTTP demo passed 6 of 37 scored server conformance scenarios. Isolated runs passed 10. The client conformance suite remains open. Use synthetic data only. No stable API or production support.
