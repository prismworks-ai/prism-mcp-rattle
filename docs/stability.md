# API stability review · 2026-12-23

**Decision for 0.1.0-preview.23 · keep the research preview.** Pin the exact source and runtime pair. Do not promise source compatibility, declare MCP conformance or deploy this candidate to production. The main blockers are gaps in optional features, breaking enum additions since preview.9 and an unqualified toolchain. This review covers the [pinned MCP revision](schema/README.md) and the [optional pins](../tools/compat/pins.json). See the [changelog](../CHANGELOG.md) for what ships in the preview.

## Coverage by operation

MCP 2026-07-28 has ten request methods, eight notification names and three embedded requests in the pinned [inventory](schema/inventory.json). The columns describe each role. **Local** means Rattle tests in memory or over stdio. **Peer** means the [TypeScript SDK 2.6.0 stdio matrix](peer.md) exercised both roles in the indicated subset. **HTTP** means a [loopback exercise](remote.md). A named role limits the claim to that direction. Coverage of one exchange gives no guarantee for other options, transports or implementations.

| Wire name | Server | Client | Evidence and limits |
| --- | --- | --- | --- |
| `server/discover` | Reports configured capabilities and revision | Checks versions and capabilities | Peer and HTTP. Direct calls can skip discovery. |
| `tools/list` | Filters the catalog and issues cursors | Checks definitions and page scope | Peer and HTTP. Two synthetic tools. |
| `tools/call` | Checks input, policy, cancellation and output | Checks direct or discovered contracts | Peer and HTTP. [V1](verification.md) covers one decoded stock decision only. |
| `resources/list` | Lists visible entries | Validates and pages entries | Peer and HTTP. Multi-page exercise local. |
| `resources/templates/list` | Lists allowed templates | Checks template definitions | Peer and HTTP. Restricted expansion grammar. |
| `resources/read` | Authorizes a URI and returns bounded content | Checks returned URI and content | Peer and HTTP. No external retrieval. |
| `prompts/list` | Lists visible prompts | Validates definitions | Peer and HTTP. The conformance fixture supplies descriptions. |
| `prompts/get` | Checks arguments and renders messages | Validates roles and blocks | Peer and HTTP. Treat output as untrusted. |
| `completion/complete` | Limits suggestions for both reference types | Checks bounded results | Peer and HTTP. No ranking or retrieval service. |
| `subscriptions/listen` | Checks filters and policy at delivery | Tracks the accepted subset and closure | Local and HTTP. Official client exercises the server. Explicit re-listen. |
| `notifications/cancelled` | Stops queued work and signals running work | Cancels by ID and retires requests | Local. HTTP uses disconnect for cancellation. Effects may already have occurred. |
| `notifications/progress` | Emits only with a token | Correlates and checks increasing values | Local and HTTP. No progress guarantee. |
| `notifications/subscriptions/acknowledged` | Acknowledges before changes | Verifies accepted filters and stream ID | Local and HTTP. No durable offset. |
| `notifications/resources/updated` | Publishes accepted URI changes | Invalidates reads on matched events | Local. No file watcher. |
| `notifications/resources/list_changed` | Publishes accepted resource changes | Invalidates list state | Local. Refresh explicitly. |
| `notifications/tools/list_changed` | Publishes accepted tool changes | Invalidates discovery and list state | Local. No silent replay. |
| `notifications/prompts/list_changed` | Publishes accepted prompt changes | Invalidates prompt state | Local. No automatic refetch. |
| `notifications/message` | Optional admission notice | Buffers filtered messages | Local deprecated profile only. No log sink. |
| `elicitation/create` | Issues form or URL challenges | Pauses for an explicit decision | Local and HTTP. Official client against the server. No browser or identity proof. |
| `roots/list` | Optional embedded query | Accepts reviewed local URIs | Opt-in local and HTTP fixture. No file access. |
| `sampling/createMessage` | Optional single text prompt | Requires a host decision | Opt-in local and HTTP fixture. No model execution. |

[Registered queries](compatibility.md) add one linked labels fixture on both Rattle roles. The protected Python host handles Tasks creation through selected tool calls and supports get, update and cancel with polling, up to eight confirmation forms and one SQLite owner. The [optional server referee](conformance.md#optional-tasks) exercises this host. The [Tasks client peer](peer.md#tasks-client-interoperability) covers eight cases against the TypeScript server. Notifications and distributed scheduling remain open. The separate MCP 2025-11-25 adapter handles initialization, ping and tools over serial stdio. Official peers exercised initialization, listing and invocation in both directions. There is no legacy HTTP transport.

## External conformance results

The [official suite](https://github.com/modelcontextprotocol/conformance) ran locally against the synthetic HTTP client and server using `@modelcontextprotocol/conformance@0.2.0` and the frozen `2026-07-28` requirements. [Reproduce the measurements](conformance.md) using the matching source and runtime. Each profile has its own catalog and limits.

### HTTP client

Previews .16 through .23 passed **32 of 32 scored scenarios** individually. The seven protocol and 25 authorization cases recorded 394 successful checks, 390 informational results, five skips and no warnings or failures. Seven authorization cases passed by deliberately refusing unsafe or exhausted flows. Seven additional unscored client scenarios were excluded.

The metadata fixture omits optional roots, sampling and elicitation capabilities. The modern client also omits legacy `initialize` and `notifications/initialized` requests. Those account for all five skips. The header test also exercises two valid empty resource replies. The input retry test checks that an untagged final result triggers no retry. The SDK rejects that reply. See the [client profile](conformance.md#run-the-client-scenarios) for details. The loopback authorization fixture simulates consent over plain HTTP. This evidence does not qualify real issuers, token storage or browser flows.

### HTTP server

| Profile | Shared scenarios passed | Isolated scenarios passed | Shared busy responses |
| --- | ---: | ---: | ---: |
| Published preview.12 stock peer, four total workers | 6 / 37 | 10 / 37 | 68 |
| Preview.13 through preview.23 conformance fixture, four active calls and eight total workers | 37 / 37 | 37 / 37 | 0 |

The original stock profile lacked the required fixtures. Unused cursors could hold every worker. The new profile runs the actual Rattle driver with a separate synthetic catalog. It supports the diagnostic tools, returns requested resource identifiers in read errors, accepts bounded optional reply metadata and reports progress at three milestones. A separate control exercises cursor recovery on the four-worker stock host.

Previews .16 through .23 recorded **114 successful checks, no failures, one warning, five skips and one informational result** in each scored run. Preview.15 had 113 successes and two warnings. The missing-input probe now receives a fresh challenge. The extra-key probe skips the initial challenge and still expects immediate completion. The server discards those unsolicited answers. With valid state it ignores unrelated keys and completes exactly once. See [the retry controls](conformance.md#input-retry-controls). `server-stateless` passed all 25 exercised checks. The fixture does not advertise subscriptions, so five subscription checks were skipped. The [HTTP peers](peer.md#http-peers) exercise subscriptions separately.

The shared run also executed 13 unscored scenarios. Preview.16 had eleven unscored failures. Preview.17 passed the [schema and custom header probes](conformance.md#schema-and-custom-header-probes) on both shared and fresh hosts. Only the nine optional Tasks scenarios still had failures. Previews .18 through .23 retain those results with Tasks disabled. The [optional server run](conformance.md#optional-tasks) passed all nine applicable scenarios and 44 checks separately. The notification placeholder is excluded. These results apply only to the tested profiles. They do not establish an SDK tier or production readiness.

## Public API and migration

Preview.23 adds an optional [FIFO scheduler](compatibility.md#schedule-the-oldest-ready-task). Back up the database with the old host stopped. Opening the store adds a ticket table and triggers, preserving the v1 task rows. Manual scheduling is still the default. In a local .22 → .23 → .22 → .23 exercise, cancelled rows stayed cancelled, partial approval continued, and the next claims respected the saved ticket order. Retain matching code and a backup for rollback.

Preview.22 [bounds deferred workers](compatibility.md#worker-limits-and-overload) on the optional Python host. Existing serial schedulers work unchanged. Concurrent schedulers should handle `WorkerBusy` before claim and use the observed generation on a later attempt. The default is four worker slots. The dispatch budget now reserves polling and cancellation capacity. These limits leave the core Rattle profile and storage format unchanged.

Preview.21 changes the lifetime of the optional Python Tasks host. Exiting `serve` now calls [shutdown](compatibility.md#cancellation-and-shutdown). Stop scheduling before exit and create a new host for the next session. A timeout requires checking cleanup before replacement. The store format, default core profile and Rattle declarations are unchanged.

Preview.20 adds [recovery snapshots](compatibility.md#recovery-and-expiry) and optional generation checks to the Python scheduler. Existing `pending(owner)` callers still work. Pass `generation=entry.generation` when resuming queued work. Opening the database now removes expired rows immediately, and a stricter approval count can fail queued work. Keep the existing SQLite format. The six-host test measures a process exit before commit on a single machine. External effects still need independent receipts.

Preview.19 adds `TaskClient.poll` to the optional Python profile. The client now rejects contradictory task fields, empty or unsupported task prompts and conflicting nested discriminators. It accepts both the untagged inline result in the [pinned extension examples](https://github.com/modelcontextprotocol/ext-tasks/blob/09781e83a0ff0367b7df591ceb21ad9562d0e229/specification/2026-07-28/tasks.md) and the official server's tagged inline result. The outer `tasks/get` result still requires `resultType: "complete"`. There is no Rattle API or storage migration.

Preview.18 keeps the 102 reviewed Rattle declarations unchanged. The Python [Tasks policy](compatibility.md#choose-the-task-policy) adds optional required tools and per-tool confirmation counts. Existing `confirm=True` configurations and previously stored single approvals remain readable. Older hosts cannot process multiple pending questions. Drain or expire outstanding work before rollback and keep the original store with its matching host. The stock rollback drill does not exercise a live task database.

Preview.17 adds two tools to the synthetic conformance profile and tightens [Base64 header validation](remote.md#custom-header-values) across HTTP profiles. Generate mirrored values with the adapter or a canonical UTF-8 Base64 encoder. Excess padding that some Python versions previously accepted now fails before dispatch. The ordinary stock catalog is unchanged. For rollback use the matching preview.16 source and runtime.

Preview.16 changes [server retry handling](interactions.md#retry-with-a-fresh-request-id). A client that previously treated `-32602` as the only response to missing answers must also handle a replacement challenge. Present it for review with the new keys and state. Preserve the original deadline. A changed or consumed handle still fails.

Preview.15 accepts exact integral decimal or exponent notation for resource sizes, completion totals, sampling budgets and cache TTLs. Negative and fractional counts fail. TTLs above the unsigned 64-bit range now fail validation. Previously the client could accept an oversized TTL and silently treat it as stale. Send whole milliseconds within the range. Client storage still caps freshness at one day. Numeric request IDs and progress tokens keep their previous integer spelling requirements. See the [schema review](schema/README.md#reference-differences).

The [reviewed declarations](api-review.json) list all 102 documented Rattle symbols in nine public modules. The comparison with the pinned preview.9 source found **89 unchanged, 10 added, 3 changed and 0 removed**. The declarations in preview.10 through preview.23 match. The surface check compares declared types, fields, variants, function signatures and stock contracts in this project's restricted syntax. It cannot establish behavioral, binary, trait or downstream source compatibility.

| Module | Symbols | Review and migration |
| --- | ---: | --- |
| [catalog](catalog.md) | 16 | Keep one frozen epoch. Use `Context::new` and a fresh permit per attempt. Audit revocation and host grants. |
| [server](server.md) | 18 | Configure `with_extensions` and `with_deprecated` only before traffic. Keep bounded work and explicit teardown. |
| [client](client.md) | 33 | Review the new `Reply::Extension(String)` branch. Four optional methods register, query, configure deprecated features and drain logs. Preserve unknown outcome handling on transport loss. |
| [primitives](primitives.md) | 18 | Review exhaustive content, operation and answer matches. Pin limits and template grammar. |
| [interactions](interactions.md) | 5 | Handle `Roots` and `Sample` in both `Challenge` and `Decision`. Decline unapproved requests. Do not interpret text as authority. |
| [extensions](compatibility.md) | 4 | New `Descriptor`, `Route`, `Registry` and `Registry::freeze`. Reject unsupported revisions before invocation. |
| [schema](json-schema.md) | 4 | Preserve schema compilation failures and evaluation budgets. No automatic network resolution. |
| [stock](verification.md) | 2 | Synthetic decisions with a narrow proof scope. Review every assumption before reuse. |
| [testing](developer-experience.md) | 2 | In-memory helpers for an idle driver. Keep host and transport tests separate. |

**Breaking source change from preview.9.** Exhaustive matches must handle the new enum variants even when optional features are disabled. Rebuild consumers and generated apps from the chosen SDK sources. Preserve your tool definitions and reapply custom handlers in a fresh scaffold. Recheck success, malformed arguments and denial. Keep credentials, cursors, subscription IDs and continuations out of migration data.

**Behavioral change from preview.10.** Requests missing required metadata now get HTTP 400 and `-32602` before header comparison. A valid body with a missing or inconsistent mirror still gets `-32020`. Update error handling accordingly. The [HTTP host](remote.md), [compatibility adapters](compatibility.md), CLI, generated project layout and store format remain experimental. The packaged launcher uses 384 MiB since preview.10.

**Behavioral changes from preview.12.** Restart an evicted cursor from page one. Missing and denied reads now return the validated request URI in `error.data.uri`. Redact it in logs. The optional [compatibility codecs](compatibility.md#review-deprecated-input) accept bounded root names and sampling stop reasons.

## Reproduce the review

From the source root use Python 3.10+ for the offline checks. The first command checks signatures against the snapshot, validates documentation and requires a matrix row for every pinned wire name. Packaging repeats the declaration and inventory check. The second command runs negative controls. The optional third command is for maintainers who retained the earlier, unpublished preview.9 source archive. It compares an already verified archive by digest without extracting or executing it. Skip it on a fresh public checkout.

```sh
python3 tools/stability.py
python3 tools/test_stability.py
python3 tools/stability.py --baseline build/preview/0.1.0-preview.9/prism-mcp-rattle-0.1.0-preview.9-source.tar.gz
```

After [building both packages](preview.md), run the [HTTP](remote.md) and [compatibility](compatibility.md) commands with their peer flags against the extracted candidate. Run `python3 tools/stability.py --evidence` to require matching core, peer, HTTP and compatibility reports and both current archives. Missing or stale evidence stops the check. This validates local consistency. It cannot authenticate reports or convert conformance failures into passes.

For the bounded rollback drill, maintainers with that prior runtime can use the HTTP environment, Docker and two verified extracted runtime directories. Set `previous` to preview.17 and `runtime` to the current candidate. Previews .18 through .23 share an executable, so .17 is the latest distinct binary for this drill. Run `python -m tools.rehearsal "$previous" "$runtime"`. The [drill](../tools/rehearsal.py) starts a fresh stock host for each phase. It exercises three concurrent calls per batch with a valid SKU, wrong type and denied SKU. The local run completed 3 old, 120 candidate and 3 rollback requests, checked replies by ID and drained all workers. The measured timings in `build/rehearsal.json` are machine-specific. This checks executable replacement under the current host. It does not test a rolling fleet, retained sessions, sustained traffic or a database downgrade. For Tasks, [drain and reconcile](compatibility.md#defer-a-tool) before reverting the entire host.

## Hosts, maintenance and reopening criteria

- The target is Linux amd64. A clean rebuild of preview.10 from its source archive on Apple Silicon with OrbStack reproduced the full Lima verification report, including the same executable digest and 17 mutation rejections. Preview.11 and preview.12 retain those Rattle inputs. Preview.13 changed the executable and was checked on OrbStack. Preview.14 changed the executable again and was checked in Lima with Rosetta. Previews .15 through .17 were checked on OrbStack. Both engines used the same machine and pinned compiler image. Native AVX2 bootstrap, Bazel, independent reproduction, separate Linux hosts and Windows through WSL 2 remain unqualified. See [setup](setup.md).
- Maintain one active preview line. No backport window, service commitment or stable interface is offered. Pin SDK, compiler, wire revision, dependencies and extensions separately. For any public change compare the prior artifact, review the complete declaration delta, document behavior and rollback, and rerun affected tests before updating the snapshot. Review [schema discrepancies](schema/README.md#reference-differences) on every revision change. Never regenerate a baseline only to silence a failing check.
- Reconsider stability after the client and server results receive independent review, representative downstream builds migrate, the [proof assumptions](verification.md) receive independent review, supported hosts reproduce the build and load, cancellation, failure recovery and upgrade drills meet documented limits. Keep the [41 reviewed differences](schema/README.md#reference-differences) under regression checks and review unsupported JSON Schema features separately. Record omissions per profile.
- [Upstream Rattle](https://github.com/anthropics/rattle) remains a research preview. Production suitability requires separate toolchain, operational, identity and external deployment qualification. Original work uses [Apache-2.0](../LICENSE). Check the [notices](../NOTICE.md) before redistribution and follow the [security policy](../SECURITY.md) for private reports.
