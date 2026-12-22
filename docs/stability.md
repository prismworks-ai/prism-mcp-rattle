# API stability review · 2026-12-22

**Decision for 0.1.0-preview.12 · keep the research preview.** Pin the exact source and runtime pair. Do not promise source compatibility, declare MCP conformance or deploy this candidate to production. The main blockers are a failing external server suite, incomplete client qualification, breaking enum additions since preview.9 and an unqualified toolchain. This review covers the [pinned MCP revision](schema/README.md) and the [optional pins](../tools/compat/pins.json). See the [changelog](../CHANGELOG.md) for what ships in the preview.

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
| `prompts/list` | Lists visible prompts | Validates definitions | Peer and HTTP. Fixture lacks a description expected by the external suite. |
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
| `roots/list` | Optional embedded query | Accepts reviewed local URIs | Local deprecated profile only. No file access. |
| `sampling/createMessage` | Optional single text prompt | Requires a host decision | Local deprecated profile only. No model execution. |

[Registered queries](compatibility.md) add one linked labels fixture on both Rattle roles. The protected Python host handles Tasks creation through selected tool calls and supports get, update and cancel with polling, a single confirmation form and one SQLite owner. No independent Tasks peer, task notifications or distributed scheduler. The separate MCP 2025-11-25 adapter handles initialization, ping and tools over serial stdio. Official peers exercised initialization, listing and invocation in both directions. There is no legacy HTTP transport.

## External conformance results

These measurements use the preview.11 demo and HTTP host. Preview.12 retains their code and dependency pins. The [official suite](https://github.com/modelcontextprotocol/conformance) ran against the synthetic four-worker HTTP peer profile on this host. We used the frozen 2026-07-28 server requirements in `@modelcontextprotocol/conformance@0.2.0`. **6 of 37 scored scenarios passed together.** The CLI returned failure. The 13 unscored extension and pending scenarios are excluded. Passing negative checks against an unavailable fixture can overstate support. No tier claim follows.

- The run recorded 68 busy admissions. A first page can reserve a worker until its cursor expires. Running each scored scenario with a fresh listener and pool gave **10 of 37** passes and no busy admissions. This diagnostic rerun cannot replace the shared-server result.
- `server-stateless` moved from 18 passing checks out of 25 to 21 after fixing missing request metadata. All four remaining failures reported missing diagnostic tools for capabilities, streaming elicitation and logging.
- Other failures include unknown fixture tool names, prompt and resource mismatches, missing prompt description and unsupported interaction fixtures. The demo catalog differs from the suite's reference catalog. Repeat against a dedicated fixture using the same drivers and policy checks. Preserve failing results until verified.
- The official client-role conformance suite still needs a scenario runner. The existing peer and synthetic issuer tests cover selected exchanges only.

To reproduce, start the [plain loopback server](remote.md) with `python -m tools.remote "$runtime" --serve` in the HTTP environment. In another terminal set `url` to its printed endpoint and run the following from the source root. The CLI installs under the ignored build directory. Keep raw logs local. Expect a nonzero exit.

```sh
npm install --prefix build/referee --ignore-scripts --no-audit --no-fund --save-exact @modelcontextprotocol/conformance@0.2.0
build/referee/node_modules/.bin/conformance server --url "$url" --requirements 2026-07-28 -o build/conformance
```

For diagnosis restart the listener before each scenario, then replace `--requirements 2026-07-28` with `--spec-version 2026-07-28 --scenario server-stateless` or another individual name from the installed requirements file. Never point the suite at a live deployment.

## Public API and migration

The [reviewed declarations](api-review.json) list all 102 documented Rattle symbols in nine public modules. The comparison with the pinned preview.9 source found **89 unchanged, 10 added, 3 changed and 0 removed**. The declarations in preview.10 through preview.12 match. The surface check compares declared types, fields, variants, function signatures and stock contracts in this project's restricted syntax. It cannot establish behavioral, binary, trait or downstream source compatibility.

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

## Reproduce the review

From the source root use Python 3.10+ for the offline checks. The first command checks signatures against the snapshot, validates documentation and requires a matrix row for every pinned wire name. Packaging repeats the declaration and inventory check. The second command runs negative controls. The optional third command is for maintainers who retained the earlier, unpublished preview.9 source archive. It compares an already verified archive by digest without extracting or executing it. Skip it on a fresh public checkout.

```sh
python3 tools/stability.py
python3 tools/test_stability.py
python3 tools/stability.py --baseline build/preview/0.1.0-preview.9/prism-mcp-rattle-0.1.0-preview.9-source.tar.gz
```

After [building both packages](preview.md), run the [HTTP](remote.md) and [compatibility](compatibility.md) commands with their peer flags against the extracted candidate. Run `python3 tools/stability.py --evidence` to require matching core, peer, HTTP and compatibility reports and both current archives. Missing or stale evidence stops the check. This validates local consistency. It cannot authenticate reports or convert conformance failures into passes.

For the bounded rollback drill, maintainers with that prior runtime can use the HTTP environment, Docker and two verified extracted runtime directories. Set `previous` to preview.9 and `runtime` to the current candidate. Run `python -m tools.rehearsal "$previous" "$runtime"`. The [drill](../tools/rehearsal.py) starts a fresh stock host for each phase. It exercises three concurrent calls per batch with a valid SKU, wrong type and denied SKU. The local run completed 3 old, 120 candidate and 3 rollback requests, checked replies by ID and drained all workers. The measured timings in `build/rehearsal.json` are machine-specific. This checks executable replacement under the current host. It does not test a rolling fleet, retained sessions, sustained traffic or a database downgrade. For Tasks, [drain and reconcile](compatibility.md#defer-a-tool) before reverting the entire host.

## Hosts, maintenance and reopening criteria

- The target is Linux amd64. A clean rebuild of preview.10 from its source archive on Apple Silicon with OrbStack reproduced the full Lima verification report, including the same executable digest and 17 mutation rejections. Preview.11 and preview.12 retain those Rattle inputs. Both engines used the same machine and pinned compiler image. Native AVX2 bootstrap, Bazel, independent reproduction, separate Linux hosts and Windows through WSL 2 remain unqualified. See [setup](setup.md).
- Maintain one active preview line. No backport window, service commitment or stable interface is offered. Pin SDK, compiler, wire revision, dependencies and extensions separately. For any public change compare the prior artifact, review the complete declaration delta, document behavior and rollback, and rerun affected tests before updating the snapshot. Review [schema discrepancies](schema/README.md#reference-differences) on every revision change. Never regenerate a baseline only to silence a failing check.
- Reconsider stability after dedicated server and client conformance fixtures pass the chosen requirements, representative downstream builds migrate, the [proof assumptions](verification.md) receive independent review, supported hosts reproduce the build and load, cancellation, failure recovery and upgrade drills meet documented limits. Review the 41 schema comparison locations and unsupported JSON Schema features. Record omissions per profile.
- [Upstream Rattle](https://github.com/anthropics/rattle) remains a research preview. Production suitability requires separate toolchain, operational, identity and external deployment qualification. Original work uses [Apache-2.0](../LICENSE). Check the [notices](../NOTICE.md) before redistribution and follow the [security policy](../SECURITY.md) for private reports.
