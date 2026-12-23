# Changelog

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
