# MCP conformance on loopback

Use these checks to evaluate the **2026-07-28 HTTP client and server** on synthetic inputs. Use [preview.23](preview.md#verify-and-run-the-prebuilt-demo) with its matching Linux amd64 runtime. Preview.16 predates the Tasks fixture and the schema and custom header probes. The earlier preview.12 runtime predates this profile. See the [stability review](stability.md#external-conformance-results) for the comparison and remaining gaps.

## Run the suite

Download both [release archives](preview.md#verify-and-run-the-prebuilt-demo) or [build them from source](preview.md#build-the-archives-from-source). Extract both into a fresh directory, enter the extracted source directory and start Docker with Linux amd64 support. Use Python 3.11+, Node.js 22+ and npm on macOS, Linux or Windows through WSL 2. Run these commands in the same shell.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r tools/remote/requirements.txt
npm --prefix tools/referee ci --ignore-scripts --no-audit --no-fund
runtime="../prism-mcp-rattle-0.1.0-preview.23-linux-amd64"
python -I "$runtime/launch.py" --check
python -m unittest tools.remote.test_remote tools.test_conformance tools.referee.test_client
python -m tools.conformance "$runtime"
```

The first install and Docker image pull require network access. Run in an isolated environment with no inbound network access. The [server runner](../tools/conformance.py) starts an unauthenticated listener on `127.0.0.1`. The client suite below uses the referee's own temporary HTTP services, which can listen on wildcard interfaces. Use only synthetic data and credentials.

The [npm lock](../tools/referee/package-lock.json) pins the [official referee](https://github.com/modelcontextprotocol/conformance) and its dependencies. The runner checks version `0.2.0` and SHA-256 `ae2f4f6210fd729e2e318edd5bbfa31a43cee0bc608e48052fa26dbf1d939b57` for the installed frozen requirements. Change the lock, digest and expected scenario inventory together after review. Never edit the installed requirements or set expected failures.

## Optional Tasks

Tasks stays off on the core server. Its shared report retains nine unscored failures on that host. To test the [protected polling profile](compatibility.md#defer-a-tool) separately, use the same environment and matched archives as above.

```sh
python -m unittest tools.compat.test_tasks tools.test_conformance
python -m tools.task_conformance "$runtime"
```

The [runner](../tools/task_conformance.py) first offers Tasks to the core server and checks that discovery omits it, `tasks/get` returns `-32601` and no tool runs. A separate local control lists all seven tools, completes a deferred greeting, checks structured output against the advertised schema and rejects a replay. The runner then selects the nine runnable extension scenarios from the frozen unscored inventory. The pinned CLI treats extensions as independent of the core timeline. Use `--scenario` without `--spec-version` for these cases. No installed referee files or expected failures are changed.

Each scenario gets a fresh synthetic identity, temporary SQLite store, TLS endpoint and separate [Rattle tool catalog](../src/conformance.rt). The CLI cannot sign in. A temporary HTTP relay on `127.0.0.1` supplies the synthetic bearer token to that fixed TLS endpoint. It forwards the request body and MCP headers unchanged, including deliberately mismatched values. Run this only on a trusted test machine. Anyone with local access to the temporary URL could invoke this synthetic host. The fixture never deletes a file or accesses a real account.

| Scenario | Applicability and result on preview.23 | Checks passed |
| --- | --- | ---: |
| `tasks-lifecycle` | Sync call, work, completion, business error, protocol failure and cancellation | 9/9 |
| `tasks-capability-negotiation` | Discovery, missing capability, synchronous fallback and per-call opt-in | 5/5 |
| `tasks-wire-fields` | Millisecond fields, retention and inline result metadata | 4/4 |
| `tasks-request-state-removal` | Creation and polling omit retry state | 3/3 |
| `tasks-mrtr-input` | Pending forms, resume and partial answers | 4/4 |
| `tasks-request-headers` | Matching routing headers accepted and mismatches rejected | 5/5 |
| `tasks-dispatch-and-envelope` | Removed methods, server choice, legacy hint, immediate retrieval and unknown IDs | 9/9 |
| `tasks-required-task-error` | A required tool reports `-32021` and the missing extension | 3/3 |
| `tasks-mrtr-composition` | Collect a name on a synchronous retry, then return a task whose result uses it | 2/2 |
| `tasks-status-notifications` | Excluded. The profile uses polling and the pinned referee emits a skip for this placeholder. | — |

**9/9 applicable scenarios, 44/44 checks**, including wire validation for each scenario. This result measures the optional server profile. It does not change the core client or server scores. The before-creation challenge and delayed job scheduler are fixture code. Actual task creation, updates, cancellation, execution and polling use the optional host. The local control uses the SDK’s own Tasks client. The referee measures the server. The [independent client peer](peer.md#tasks-client-interoperability) has a separate report. The separate [restart drill](compatibility.md#recovery-and-expiry) tests a local crash before commit. Distributed scheduling remains unqualified.

Inspect `build/task-conformance.json` for pinned inputs, the default control, exclusions, process exits, worker counts and per-scenario IDs and statuses. Missing, duplicate, skipped or failing checks in a selected scenario fail the run. The report omits task handles, challenge state, bearer tokens and raw traffic.

## Run the client scenarios

Activate the same HTTP environment and use the same locked referee and extracted runtime as above. From the matching source root, run the following command.

```sh
python -m tools.referee "$runtime"
```

The [client runner](../tools/referee/__main__.py) reads the 32 required client names from the digest-checked document. It invokes the official `client` command separately for each one with `--scenario` and `--spec-version 2026-07-28`. This keeps only one synthetic client and referee active at a time. Seven unscored extension or later scenarios are listed as excluded and are never counted. No client expected-failures file is used.

Review `build/client-conformance.json`. The report records the inputs, scenario names, exit codes, check IDs and statuses, and whether the client finished or refused the transaction as intended. A warning, failed check, nonzero referee exit, missing success or unexpected client outcome fails the scenario. The runner continues to collect the other outcomes. The referee may allow a crashed process in some negative cases. The additional host check requires the specific reason for rejection and a cleanly reaped worker. Raw CLI logs, context and messages stay in a temporary directory and are discarded.

### The seven protocol scenarios

The [Rattle client](../src/conformance_client.rt) creates every request. The [HTTP bridge](../tools/remote/client.py) performs transport and header mapping. The host chooses only the scenario and local endpoint. New processes isolate pending IDs and capabilities.

| Area | Behavior under test |
| --- | --- |
| Tool call | List tools, compile the discovered addition contract and call it with two numbers. |
| Request metadata | Include the pinned revision, client information and capabilities. After a correlated `-32022` retry this read-only list once with a fresh ID only if the peer explicitly supports the pin. |
| Input retries | Keep state on the original paused request, interleave an unrelated call, submit a reviewed synthetic boolean, and omit state when the challenge supplied none. |
| Standard headers | Exercise tool names, percent-encoded URIs, query strings and prompt names. Decode both resource replies as empty `contents` arrays. |
| Custom headers | Mirror annotated text, booleans and integers. Check whitespace, Unicode, control characters, empty strings, omitted fields and unannotated values. |
| Invalid annotations | Reject malformed or duplicate annotations before exposing contracts. Only the valid tool can be called. |
| Schema references | Reject the unsupported network reference during local compilation. Never fetch the advertised URI. |

The retry server deliberately omits `resultType` on its final call. The referee counts this check as successful when the client does not retry. The pinned modern client rejects the untagged result as malformed. The [reference](schema/schema.ts) requires this field from modern servers and specifies a default for earlier servers. The referee cannot distinguish rejection from decoding an untagged success. This run does not demonstrate legacy decoding.

### The 25 authorization scenarios

The [synthetic authorization host](../tools/referee/oauth.py) handles the referee's HTTP challenges. The Rattle process lists tools and invokes only `test-tool`. Token exchange stays outside the process. The host validates the resource, discovers the authorization server, checks the exact issuer and endpoints, and uses the [same PKCE and state helpers](../tools/remote/auth.py) as the protected example. It checks redirect fields without opening a browser or visiting the callback.

Coverage includes registration and issuer-bound pre-registration, the fixture's client metadata identifier, three token authentication methods, scope selection and escalation, offline-access requests, issuer migration, and strict callback issuer comparison. Registration and grants are discarded on issuer change. A 403 challenge can add scopes to the existing grant only once. There is no retry on timeout or ambiguous tool failure. Seven negative cases require deliberate refusal, including missing or mismatched issuer values, invalid resource metadata and repeated scope denial.

Use only the pinned synthetic referee. The client adapter accepts literal loopback or the referee's `localhost` spelling and dials `127.0.0.1` directly. The upstream CLI starts local mock services and may listen on wildcard interfaces. Use an isolated machine or network. Never pass real accounts or credentials. The fixture accepts plain HTTP, simulates consent and uses temporary credentials. It does not host a real client metadata document, persist tokens or exercise refresh. The [protected host](remote.md) still requires its separately pinned TLS and identity policy.

## What the server runner checks

1. A four-worker stock host fills every slot with unused list cursors. Discovery must succeed, the oldest cursor must fail with `-32602` and the next cursor must still resume. A separate control checks prompt denial, malformed tool arguments, a requested log and a rejected replay of a redeemed interaction.
2. One fresh listener runs `server --requirements 2026-07-28` with all 37 scored scenarios and 13 unscored extension or pending scenarios. It stays open across scenarios. This is the primary measurement.
3. Each scored scenario runs again with `--spec-version 2026-07-28 --scenario NAME` and a fresh listener and pool. This diagnostic separates cross-request pressure from persistent failures.
4. Run two [unscored server probes](#schema-and-custom-header-probes) again on fresh hosts. Both must pass the local regression checks. They remain outside the 37 scored scenarios.
5. Inspect `build/server-conformance.json`. The report retains check IDs and statuses, process exit codes, pool counters, source and executable digests and referee pins. Raw payloads and continuation tokens stay out of the report. Raw referee output is temporary. Missing, duplicate or unrecognized reports stop the run. A failed command, scored failure, absence of any successful check in a scored scenario or a busy response fails the local check. Warnings, skips and unscored failures remain visible. Inspect them before drawing conclusions.

## Schema and custom header probes

Preview.16 exposed neither the requested contact tool nor a string parameter with `x-mcp-header`. Both checks stopped at discovery. Preview.17 registers the tools on the synthetic profile only. The stock demo is unchanged.

| Unscored scenario | What to expect on shared and isolated hosts |
| --- | --- |
| `json-schema-2020-12` | Eight successes including the wire check. The listing for `json_schema_2020_12_tool` retains `$schema`, `$defs`, `$anchor`, nested `allOf` and `anyOf`, `if`, `then`, `else` and `additionalProperties: false`. |
| `http-custom-header-server-validation` | Ten successes including the wire check. The server mirrors `test_custom_headers` argument `region` through `Mcp-Param-Region`. The referee checks Base64 decoding, literal values with incomplete delimiters, invalid characters, missing padding and an omitted header. |

Look for `unscored_isolated` and `shared.checks` in the report. The runner compares the exact expected check IDs and their counts because several header cases share IDs. `contract_control` also verifies real calls. After listing, `{"email":"test@example.invalid"}` and `{"contactMethod":"phone","phone":"123","address":{"city":"Example"}}` both reach the handler. Five negative calls including a numeric city and a missing required phone produce tool errors and zero entries. A discovered client mirrors `{"region":"Québec"}` and reaches the handler once. No external address or contact service is used.

To reproduce one probe, substitute its name for `server-stateless` in [the diagnostic command](#diagnose-one-failure). Check [the header rules](remote.md#custom-header-values) when debugging a mismatch. The two results do not qualify arbitrary schemas, other transports or optional Tasks.

## Input retry controls

The pinned referee sends `input-required-result-missing-input-response` and `input-required-result-ignore-extra-params` as initial calls. Both include answers without a prior challenge or `requestState`. Preview.15 rejected both. Preview.16 discards the unsolicited answers and asks for fresh input. This satisfies the missing-input check. The extra-keys check expects immediate completion, so it still warns. Accepting a guessed `user_name` as consent would bypass the gate.

The [dated multi-round rules](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr) distinguish extra input from a missing response and require clients to echo issued state. To test a real retry, the runner starts three separate pools and counts fixed stderr handler markers after shutdown. The negative controls require **zero entries** for unsolicited answers, a changed handle, malformed input, a different tool, replay, refusal with missing siblings and exhausted retries. The valid sequence requires **one entry** after a wrong key triggers a fresh handle and a complete response includes an extra key. Replaying either handle fails. A third pool checks a partial three-answer batch, recovery in the second round and two concurrent attempts to redeem the same handle. It requires exactly two entries overall, one for the completed batch and one for the winner of the race. See `retry_control` in the report. The runner stores neither handles nor answer content.

## What the fixture exercises

The [Rattle profile](../src/conformance.rt) uses the normal frozen tool catalog, schema checks, host grants, primitive service, interaction gate and stdio writer. Its 20 synthetic tools include content, business failure, progress, capability rejection, logging and input challenges. It also registers three static resources, a numeric URI template and five prompts. The embedded resource prompt allows only its registered example URI.

This profile uses public question names so the client can address `user_name`. The state handle stays opaque, bound to the owner, method, parameters, client and capability set, and can be consumed only once. The stock profiles keep randomized question keys. A progress token enables notices on admission, dispatch and successful worker completion. Optional sampling and roots exchange synthetic values. No URI is opened.

The [pool](../tools/remote/workers.py) permits four simultaneous operations. This fixture reserves room for four additional held or closing workers because some probes deliberately leave challenges unanswered. Eight live children is the hard ceiling. Active, held, closing and live peaks are separate maxima and can occur at different times. The paged stock demo keeps its four-worker total. See [HTTP limits](remote.md) for stale cursor and retry behavior.

## Diagnose one failure

With the environment above, run `python -m tools.remote "$runtime" --serve-conformance`. Set `url` in a second terminal to the printed endpoint. From the same source directory run the following command and then stop the listener with Ctrl+C.

```sh
node tools/referee/node_modules/@modelcontextprotocol/conformance/dist/index.js server --url "$url" --spec-version 2026-07-28 --scenario server-stateless -o build/referee-debug
```

Debug files may contain complete exchanges. Keep them local. Share only redacted check IDs and observations. A passing run covers this server, transport, fixture and revision. It leaves client conformance, authorization, optional extensions, production hosting and proof coverage separate.
