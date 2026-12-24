# Build, deployment and operations

**Research preview.** [Source and Linux amd64 packages](preview.md) are available for isolated evaluation. Restrict work to isolated research environments with synthetic data. [Upstream Rattle](https://github.com/anthropics/rattle) has known holes and is unsuitable for production. Deployment here means making a research experiment repeatable.

## Choose the smallest environment

| Goal | Minimum environment | Completion signal |
| --- | --- | --- |
| Review protocol examples | Python 3, `jsonschema` 4 and pinned schema file | [Static check](developer-experience.md) succeeds. Available today. |
| Scaffold a [local app](developer-experience.md#build-a-local-app) | Docker setup, `python3 tools/kit.py doctor` and `python3 tools/kit.py new build/stock-demo` | In the new directory, `python3 dev.py test` verifies one handler entry for three attempts. |
| Run the [Rattle client](client.md) | Docker setup and `python3 tools/client.py` | Both processes exit or the host escalates and waits. Six supervised scenarios pass, including [interactions](interactions.md). |
| Try [resources, prompts and completions](primitives.md) | Python 3.10+ and Docker | `python3 tools/client.py` exercises both drivers. `python3 tools/serve.py --peer` exposes the synthetic service. |
| Exercise [local registration and invocation](catalog.md) | Python 3.10+ and the [Docker setup](setup.md) | `catalog: ok` in the positive run and compiler rejection of permit reuse in the full run. |
| Change the stock proofs | [Pinned Linux amd64 container](setup.md) on a compatible Docker engine | Positive and mutated runs produce opposite checker results. |
| Evaluate the [prebuilt preview](preview.md) | Python 3.10+ and Docker with Linux amd64 support | Offline checks and six demo exchanges succeed without a compiler. |
| Run the [sample server](server.md) | Python 3.10+ and a local Docker engine | `python3 tools/serve.py` accepts direct and discovery-first messages. Close stdin to drain accepted calls. |
| Check [TypeScript interoperability](peer.md) | Docker setup plus Node.js 22+ and npm | Both directions pass direct and discovery-first sessions. All four executable digests match the checked example. |
| Evaluate [loopback HTTP](remote.md) | Source and matching Linux runtime, Docker, Python 3.11+ and optional locked dependencies | Protected call, overload, lost-state rejection and stock-only restart pass locally. |
| Evaluate scale | Two replicas, controlled load source, optional shared state and event provider | Cross-replica retries and stream teardown respect scope and budgets. |

## P0 builder handoff

Start with [Anthropic revision 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56). The [build guide](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md) estimates four to six hours for bootstrap on twelve cores with 32 GiB RAM. Budget at least 100 GB for upstream testing plus build and cache headroom. Check AVX2, GCC, Bazelisk, rustup, shell and GNU utilities before work. These are upstream estimates. Measure our own.

On Apple Silicon, the [OrbStack path](tooling.md) has executed a checked build with the pinned prebuilt compiler. Use a separate native Linux lane to qualify source bootstrapping and release artifacts. Send only the project checkout and pin file. Use ephemeral workers with restricted network and no release secrets. Separate caches by toolchain, trust level, dependencies and proof mode. Rebuild once from clean inputs before accepting a cache.

Compare a maintained [community fork](https://github.com/openrattleorg/rattle) in an independent lane if necessary. Changing compilers invalidates prior evidence until reproduced. Never substitute an unproved build for the checked path.

## Packaging and startup

The [preview builder](../tools/preview.py) generates two archives and a checksum file. The [launcher](../tools/launch.py) uses a separate Alpine runtime pinned by digest with 384 MiB of memory, two CPUs, 32 processes and 64 MiB of temporary executable storage. The previous 256 MiB limit caused an out-of-memory exit under amd64 translation in a local Apple Silicon VM. Recheck memory headroom for your workload. It sends the binary over a pipe, checks the digest in the container and starts the server without a host mount. The source archive retains build pins and the independent peer harness. See [preview installation and recovery](preview.md). The following steps describe the broader deployment design.

1. Validate the artifact identity and host features. Load non-secret configuration and resolve required secret references from the host. Reject unknown settings and invalid budgets.
2. Freeze the catalog. Verify all required providers, policies and storage capabilities. Expose readiness only after startup checks pass. Never advertise missing capabilities.
3. For stdio launch an absolute executable with an argument array and a small environment allowlist. Run without network by default. Reserve stdout for protocol traffic. End on EOF, release workers and drain stderr separately.
4. For HTTP bind locally in the test network behind an authenticated boundary. Validate Origin, forwarded identity provenance, host allowlists, request limits and mirrored headers. Disable intermediary response buffering for SSE. Keep health endpoints separate and free of sensitive data.
5. Stop readiness before shutdown. Stop new work, close subscriptions gracefully, signal cancellation and drain within the grace period. Record unresolved effects as unknown. Release handles and terminate remaining workers.

### HTTP authorization contract

The [local host](remote.md#identity-and-failure-recovery) enforces one pre-registered client, resource, subject and scope. The larger deployment design below requires separate review and deployment evidence.

Follow the dated [authorization specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) and [HTTP transport](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http). Use maintained providers for TLS, protected-resource metadata, authorization-server discovery, registration, PKCE, issuer validation and token verification. Bind credentials to the intended resource and validate audience, expiry and scope. Reject invalid Origin with 403. Do not pass the incoming bearer token through to downstream services. Restrict outbound destinations and redirects. Verify routing and token handling end to end across any proxy boundary. Stdio credentials come from host-managed configuration.

## Resource budgets and observations

For the [FIFO scheduler](compatibility.md#schedule-the-oldest-ready-task), watch the claim count, maximum queue wait and worker errors alongside queued and expired work. A low average among claimed jobs can hide jobs that expired before admission.

The optional [Tasks worker limit](compatibility.md#worker-limits-and-overload) is separate from ordinary HTTP worker capacity. Account for both when sizing a host. Watch reserved slots, queued work, expired tasks, cleanup errors and admission refusals. Check that polling and cancellation still work under load. Never use task handles as metric labels.

The stdio driver runs one handler at a time, accepts eight outstanding calls and bounds the input event channel to eight messages. A dedicated writer flushes in order. The pump fails the connection on 16 outstanding output frames plus another write, more than 4 MiB of payload or a two-second stall. A blocked OS write may outlive driver shutdown. Retain the process watchdog for blocked I/O and uncooperative host code. See [interaction limits](interactions.md). The larger limits below are planning hypotheses. They are neither MCP requirements nor measured capacity.

| Control | Starting value | Exercise |
| --- | --- | --- |
| Frame or request body | 1 MiB, depth 64 | Reject oversize input before unbounded allocation. Test exact boundary and one byte over. |
| Ordinary pending requests | 32 per process, 8 per principal | Apply fair admission and reject overload before invoking a handler. |
| Queued output | 4 MiB per connection and 32 MiB total | Backpressure the producer, cancel stalled streams after a bounded interval. |
| Normal deadline | 30 seconds including queue time | Propagate remaining time. Consent and streams need separate explicit limits. |
| Multi-round work | 5 rounds and 120 seconds total | Stop loops and release state. Never extend on each retry. |
| Subscriptions | 8 per principal, 64 per replica | Recheck permissions, expire idle leases and cap queued events. |
| Drain | 15 seconds | Verify cleanup and uncertain dispositions after forced termination. |

Give schema evaluation, transport decompression, attachments, logs and task state separate byte and work ceilings. Disable optional compression until decoded size can be bounded. Size memory using measured per-request and per-stream peaks plus shared caches, queue caps and headroom. Reject impossible configurations at startup.

Collect bounded counters by method class, revision, transport, outcome and rule. Measure queue time, p50/p95/p99 latency, memory high-water mark, active streams, cancelled work, denied calls and handler entries. Use opaque operation references in scoped logs only. Keep raw arguments, credentials, headers, URLs, prompt content, state and personal identifiers out of logs. No outbound telemetry by default.

Test cold and warm runs, mixed request sizes, one slow tenant, continuous cancellations, slow consumers and abrupt worker loss. Increase load until rejection begins. Record the last sustained healthy rate and drain time. A trial fails on any unauthorized entry, cross-tenant delivery, unbounded queue growth or silent duplicate execution. Establish latency targets from the measured profile before making performance claims.

See the [bounded load and rollback drill](stability.md#reproduce-the-review) for local evidence. Monitor active, held and closing workers, reclaimed cursors and busy responses. On a stale page restart listing from the beginning. Never replay a tool call on loss of state. Run the [client and server suites](conformance.md) on matching archive pairs and inspect warnings and skips.

## CI and release controls

The [SDK checks workflow](https://github.com/prismworks-ai/prism-mcp-rattle/actions/workflows/checks.yml) runs tooling, protocol inventory, optional host tests and a checked build on pull requests and pushes to main. The [Tasks client peer](peer.md#tasks-client-interoperability) runs in the regular checks job. Manual dispatch also runs the [optional Tasks server suite](conformance.md#optional-tasks) against the matching runtime. Review this report separately from the core client and server results. The workflow uses a read-only token. It cannot publish a release. Maintainers run [packaging and verification](preview.md) against a clean revision and review evidence before tagging a pre-release. The table below describes the wider qualification goals.

| Lane | Required output |
| --- | --- |
| Every change | Schema digest, link and fixture checks, deterministic generation, affected unit tests and targeted proofs |
| Trusted clean build | Full proofs with negative controls, pinned peer matrix, direct stdio transcripts and applicable conformance results |
| Scheduled regression | Schema drift report without auto-adoption, randomized cases, allocator and cancellation stress, dependency review |
| Release candidate | Clean-room reproduction, artifact provenance, dependency notices, support matrix, reviewed claim text, install and rollback drill |

Use isolated CI for untrusted contributions. No publishing credentials in build jobs. Gate each profile independently. Use separate SDK, protocol, proof and extension versions. Mark breaking changes during preview in migration notes. After stabilization apply semantic versioning to the public API. Never silently broaden the scope of an existing proof.

## Rollout and recovery

For deferred calls, stop external scheduling and wait for [Tasks shutdown](compatibility.md#cancellation-and-shutdown). If shutdown times out, keep the original database available and check for surviving workers. Follow the [Tasks recovery procedure](compatibility.md#recovery-and-expiry) before enabling scheduling on the replacement host. Preserve the owner binding and the original database. An interrupted running claim needs evidence of the operation's outcome. Keep it out of the queue.

Start with one synthetic caller and one replica, compare to the previous report, then increase controlled traffic. Pin previous binaries, config, catalog and store format. Prefer additive data changes. Drain or expire incompatible continuations before a schema switch. Test rollback with open requests and old cursors.

| Incident | First action | Recovery condition |
| --- | --- | --- |
| Unexpected admission or proof regression | Disable the affected profile, preserve sanitized evidence, mark report stale | Root cause reviewed, regression added, proof and peer suite reproduced |
| Policy service or identity unavailable | Stop protected admissions. Never switch to an allow-all policy. | Dependency healthy and negative probes pass |
| Lost reply after handler entry | Surface unknown disposition. Do not blindly retry. | Host reconciliation establishes the actual outcome or leaves it inconclusive |
| Slow consumer or queue saturation | Shed new work and terminate stalled streams within policy | Queue depth and memory return to bounded baseline |
| Incompatible upgrade | Stop rollout, drain and restore the last compatible artifact set | Synthetic success, denial and teardown tests pass |

An API stability milestone cannot remove the upstream research warning. Any change in deployment posture needs fresh toolchain review, independent assessment, incident ownership and an explicit decision.
