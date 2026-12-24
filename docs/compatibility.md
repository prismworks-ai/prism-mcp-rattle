# Optional compatibility

Start with the modern driver. Add only the profile your peer needs. The default stock server advertises none of these features. A peer cannot activate them by sending capabilities. Use synthetic data for this preview.

| Need | Enable | Boundary |
| --- | --- | --- |
| Namespaced queries | Rattle `with_extensions` on each role | Pure synchronous object queries, MCP 2026-07-28 |
| Roots, sampling or logging | Rattle `with_deprecated` per feature | Explicit input decisions and bounded log delivery |
| Deferred tools | Python `Tasks` and `TaskClient` with the [protected loopback host](remote.md) | SQLite, one owner, polling |
| Older tools peer | Separate Python [stdio adapter](../tools/compat/legacy.py) | MCP 2025-11-25, serial sessions |

## Run the checks

Verify and extract [both preview archives](preview.md) side by side. From the source directory use Python 3.11+ and [Linux amd64 Docker](setup.md) on macOS, Linux or inside WSL 2. Run the native examples and the two host test modules without installing optional packages.

```sh
runtime="../prism-mcp-rattle-0.1.0-preview.23-linux-amd64"
python3 -m unittest tools.compat.test_legacy tools.compat.test_tasks
python3 -m tools.compat "$runtime"
```

For the protected example add the HTTP dependencies. For the official legacy clients and servers add the [peer prerequisites](peer.md). Use either flag separately for a focused run. Together they run the full compatibility suite and write `build/compat-evidence.json` with source hashes, pins, binary digest and outcomes.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r tools/remote/requirements.txt
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
python -m tools.compat "$runtime" --tasks --peer
```

For the separate [Tasks client peer](peer.md#tasks-client-interoperability), run `python -m tools.task_peer` in the same environment. This check needs no runtime archive.

## Register a query

Follow [the labels provider and round trip](../src/extension_tests.rt). Define a [Descriptor](../src/extensions.rt) with an owned reverse DNS prefix, extension name, protocol, revision, dependencies and routes. Each route declares a policy action, object schemas, a byte limit, example pair and authorization callback. The server requires a handler. Keep callbacks pure, fast and nonblocking. They execute synchronously in the driver. Registration trusts linked code and provides no sandbox.

```rust
let registry = Registry::freeze(vec![labels()]).unwrap();
let mut driver = driver.with_extensions(registry).unwrap();
```

Freeze before traffic. Limits are 16 descriptors, four methods per descriptor and 64 KiB per payload. Duplicate IDs, reserved namespaces, methods outside the namespace, missing dependencies, cycles and invalid examples fail startup. Use a separate registry with `Client::with_extensions`. Discover before `Client::extension` and rediscover after invalidation. The client matches settings and dependencies and sends the negotiated settings on each call.

The example uses `org.example/labels/read` with revision `1`. Pass `{"key":"public"}` as the input. The driver validates parameters excluding `_meta` and authorizes the operation before invoking the handler. Both roles check `result.value`. `Reply::Extension` contains the validated JSON string. Unknown routes return `-32601`, missing negotiated support returns `-32021` and the private key is rejected with `-32602`. Unknown advertised extensions stay inert. The query envelope belongs to this provider. Other extensions can define different envelopes.

## Review deprecated input

For the [interaction](interactions.md) example, configure the review handler first. `Driver::with_deprecated(true, true, true)` enables roots, sampling and logging respectively. The corresponding client settings are `Client::with_deprecated(true, true, Some("info"))`. Turn off unused booleans and pass `None` for no logs. Update exhaustive matches on `Challenge`, `Decision` and `Reply` when upgrading.

- Inspect `Challenge::Roots` before supplying `Decision::Roots`. At most 16 distinct local `file:///` URIs are accepted. The decoder checks an optional display name and discards it. A root grants no file access.
- Review `Challenge::Sample` as untrusted text with a requested token budget. The profile handles a single text prompt up to 1024 requested tokens. A host may supply `Decision::Sample` with model and text. The decoder checks and discards an optional `stopReason`. Both optional strings must be nonempty and at most 4,096 bytes. No automatic model invocation.
- The example can emit an informational admission notice when no progress token is present. `Client::drain_logs` returns at most eight buffered messages, each at most 4096 bytes. Do not forward peer data to telemetry without review.

## Defer a tool

The [executable walkthrough](../tools/compat/__main__.py) defines `durable`. The [Tasks host](../tools/compat/tasks.py) owns scheduling and the [store](../tools/compat/store.py) owns transitions. Rattle still checks the tool at execution. The native query registry cannot register the reserved Tasks namespace.

1. Create a private directory on local storage. Use a separate database per issuer, resource and subject. Pass `Tasks(Store(path), subject, ["stock.lookup"], allow, confirm=True)` to `serve(pool, tls=..., policy=..., tasks=tasks)`. Bind the authenticated subject to the worker principal. Authorize creation, execution and each task method independently. Apply equivalent policy to ordinary synchronous calls, which remain available.
2. Use `TaskClient(remote).request` for explicit operations. Check discovery. Only requests advertising `io.modelcontextprotocol/tasks` with empty settings are eligible. The host chooses configured tools. Save a returned `taskId` under the caller identity. A committed creation returns `working`. Never retry a call automatically after a lost response.
3. Start the [FIFO scheduler](#schedule-the-oldest-ready-task) or manually schedule `await tasks.run(key, factory)` once per queued generation. The factory supplies a fresh matching Rattle worker. Confirmation pauses before execution. Poll `tasks/get` no faster than `pollIntervalMs`. Present the original operation and the pending question to the user. For `tasks/update` send the requested field ID and an explicit accept with boolean `confirm`, decline or cancel. Execution queues after every outstanding question has a positive answer. With manual scheduling, start the next step explicitly. The example uses a synthetic approval.
4. Poll to a terminal state or call `tasks/cancel`. Mirror the task ID in `Mcp-Name` on get, update and cancel. A tool business error is a completed result. A protocol error is a failed task. Cancellation prevents late results from replacing the terminal state. It cannot undo external effects.

### Poll a task

The optional [Python client](../tools/compat/tasks.py) offers Tasks and form elicitation on each request. Use a `Remote` bound to the intended TLS endpoint and caller. Check discovery before calling a task-required tool. A tool can still return a normal result or ask for input before creating a task.

```python
from tools.compat.tasks import ID, TaskClient

async def lookup(remote, save_handle):
    client = TaskClient(remote)
    discovery = await client.request("server/discover")
    if "error" in discovery:
        return discovery
    extensions = discovery["result"]["capabilities"].get("extensions", {})
    if extensions.get(ID) != {}:
        raise RuntimeError("The server does not offer the Tasks profile")
    reply = await client.request("tools/call", name="stock.lookup", arguments={"sku": "A17"})
    if reply.get("result", {}).get("resultType") != "task":
        return reply
    task = reply["result"]
    await save_handle(task)  # Host storage scoped to this endpoint and identity.
    return await client.poll(task, timeout=30, max_polls=60)
```

`poll` sends only `tasks/get`. It waits for the suggested interval before each request, follows changes and uses 500 ms when absent with a 10 ms minimum. It returns the whole JSON-RPC reply on `input_required`, a terminal state or an RPC error. A local deadline or read limit raises `TimeoutError` and leaves the server job alone. A transport failure also propagates. Resume using the saved task and the same identity. Never repeat the original call to recover a missing result.

On `input_required`, review the actual form and tool context. Send reviewed answers by key with `await client.request("tasks/update", taskId=task["taskId"], inputResponses=answers)` and check the acknowledgement for errors. Call `poll` again with the latest task details. Updates can take time to appear. Deduplicate pending keys in the host and never approve a form automatically. To cancel, send `tasks/cancel` explicitly with the task ID, then poll for the outcome. Keep handles out of logs.

### Choose the task policy

By default, the host falls back to native synchronous dispatch when the client omits the extension. Pass `required={"stock.lookup"}` to `Tasks` to return `-32021` with the missing extension instead. Only configured tools can be required. Keep authorization checks on synchronous and deferred paths.

Use `confirm=True` for one question per tool or `confirmations={"stock.lookup": 2}` for per-tool counts from one to eight. Unlisted tools in the latter configuration need no approval. Clients must offer form elicitation. Both `elicitation: {}` and `elicitation: {"form": {}}` work. URL-only clients cannot approve a form.

Each question has a distinct key. Submit any subset in `inputResponses`. The store ignores unknown and previously consumed keys. A malformed outstanding answer rejects the entire batch. A decline, cancellation or negative confirmation cancels the job. A partial approval leaves only unanswered keys on the next poll. All approvals come from the same authenticated subject. Multiple questions do not establish independent approvers. The optional name field on multi-question forms carries no authority and is discarded.

See the [nine referee scenarios](conformance.md#optional-tasks) for a separate, synthetic example of synchronous input before task creation and pending questions during execution.

The store uses immediate SQLite transactions, generation checks, owner-only file permissions and a 64 KiB payload bound. Capacity defaults to 128 retained tasks, configurable up to 1024. Lifetime defaults to one minute, capped at 24 hours and the original credential expiry. Unknown, expired and foreign handles have the same public error. The store deletes expired rows on open and access, including at the exact deadline. Treat the database and backups as sensitive even after expiry. This example has no encryption layer, public listing, task notifications, generic input workflow or distributed scheduler.

### Schedule the oldest ready task

Choose `await tasks.run_queue(factory)` to run eligible work for one authenticated owner in first-in, first-out order. Start it only after reviewing the [recovery snapshot](#recovery-and-expiry). The factory must create a fresh worker bound to that principal. Use a single host per owner and database. Starting this scheduler opts into execution of existing and future queued work.

```python
import asyncio
from tools.remote.server import serve

async def serve_fifo(pool, tasks, factory, tls, policy, stop):
    async with asyncio.TaskGroup() as group:
        async with serve(pool, tls=tls, policy=policy, tasks=tasks):
            group.create_task(tasks.run_queue(factory))
            await stop.wait()
    return tasks.queue_stats
```

Supply an `asyncio.Event` as `stop`. Set it to exit the HTTP context and drain the host. Keep the task group outside the serving context so the host signals shutdown before the group waits for the scheduler. A second scheduler or a manual `run` while FIFO owns the host raises `WorkerBusy`. Existing manual schedulers can keep choosing specific tasks.

- The scheduler uses `max_workers` consumers. SQLite assigns a ticket when a generation becomes eligible. The oldest live ticket for this owner wins the next claim. Worker startup and completion can occur out of order.
- A task awaiting input holds no place. Its final approval joins the tail with a new generation. Old tickets cannot authorize a new generation. Cancellation, expiry and terminal transitions remove tickets. A running claim is never queued again automatically.
- The store checks the stage, generation, owner and deadline in the claim transaction. Waiting uses the original TTL. A task expiring at the deadline cannot run. HTTP submissions and updates wake idle consumers. They also check for direct store writes every half second while idle.
- Later arrivals cannot overtake an eligible job while this scheduler controls admission. Progress depends on capacity becoming available. There is no latency guarantee or cross-host fairness policy.

`tasks.queue_stats` returns a copy of four counters for this host. `claims` counts FIFO claims, including steps that request approval. `total_wait_ms` and `max_wait_ms` measure time from the latest enqueue to claim using the store clock. Calculate the mean only when the count is positive. Clock rollback clamps negative waits to zero. Expired and cancelled jobs that never reach claim do not contribute. `worker_errors` counts handled worker or validation exceptions. Check the recovery snapshot before resolving any interrupted work. Storage and cleanup errors propagate to the supervising task group.

**Upgrade.** Stop the old host and back up the database before opening it. Opening a preview.22 database creates `prism_ready_v1` and three triggers transactionally. Existing queued rows get tickets by last update time, then SQLite row ID for ties. Earlier stores did not record exact eligibility order. The original task rows stay in place. On later opens existing tickets keep their order. Manual hosts may still select jobs by ID.

Run `python -m tools.compat "$runtime" --tasks` with the [HTTP dependencies](#run-the-checks) to repeat the [protected FIFO drill](../tools/compat/fairness.py). Add `--peer` to write the aggregate evidence.

### Worker limits and overload

Start with `Tasks(store, subject, ["stock.lookup"], allow, max_workers=2)` for a two-worker host. The default is four. Choose an integer from one through eight. Use one scheduler host per owner and database on one event loop. Budget for the ordinary HTTP `Pool` separately.

| Limit | What counts | When full |
| --- | --- | --- |
| `tasks.max_workers` | Reservations before claim through authorization, startup, execution and cleanup | `tasks.run` raises `WorkerBusy` locally before claiming the task or creating a worker. The queued generation and original expiry stay unchanged. |
| Eight concurrent dispatches | Requests using the optional host, including disconnected callers whose storage work is unfinished | Six slots can serve general requests. One slot is reserved for `tasks/get` and one for `tasks/cancel`. Excess requests receive `-32000`. |
| `Store(capacity=...)` | All retained rows, including pending approvals and terminal outcomes | New deferred submissions receive `-32000`. Existing tasks remain available for polling and cancellation. Expiry frees rows. |

For manual scheduling, keep queued work in SQLite. Use `await tasks.wait_for_capacity()` before scheduling an observed generation. It wakes on released capacity or shutdown. It does not reserve a slot, change the task or guarantee FIFO order. If another caller takes the slot, handle `WorkerBusy` and revisit the saved generation on a later pass. Never repeat `tools/call` to handle overload. Limit scheduler coroutines too. The [recovery example](#recovery-and-expiry) visits a snapshot serially.

Observe `tasks.workers_in_use` alongside `tasks.max_workers`. A task waiting for approvals consumes no worker after the scheduling step finishes. Startup failure, timeout and cancellation release the slot after successful cleanup. A failed `worker.close()` leaves process ownership uncertain. The host blocks further deferred submissions and runs, preserves polling and cancellation, and reports the failure at shutdown. Inspect surviving processes before replacing it.

The dispatch budget uses a dedicated thread pool. Reservations apply after HTTP parsing and authentication. Storage locks, slow policy callbacks and upstream transport limits can still delay or reject requests. These limits apply to one host and provide no cross-process quota.

Run `python -m tools.compat "$runtime" --tasks` with the [HTTP dependencies](#run-the-checks) for the [protected overload drill](../tools/compat/overload.py). It fills a five-row store with two worker slots. Three tasks stay queued. A sixth submission is rejected while polling and cancellation still succeed. Add `--peer` to record aggregate outcomes in `build/compat-evidence.json`.

### Cancellation and shutdown

Send `tasks/cancel` for an explicit cancellation. A successful acknowledgement also covers repeated cancellation and already terminal tasks. Poll `tasks/get` for the outcome. The first terminal transition committed in SQLite wins. Cancellation cannot reverse a tool's external effects.

| Event | What the host does | What to check |
| --- | --- | --- |
| Cancellation during worker startup | Stops the pending start and closes the worker. Rechecks the claim before dispatch. | A cancellation observed before dispatch prevents handler entry. |
| Cancellation during execution | Stops reading the reply and asks the active worker to cancel when closing its stdio connection. | A late result or error cannot overwrite `cancelled`. |
| Cancellation races with completion | Serializes both writes against the same generation. | The result remains readable if completion committed first. |
| Scheduler cancellation, worker timeout or shutdown | Interrupts outstanding work and waits for cleanup. An already submitted database write can finish. | Inspect the [recovery snapshot](#recovery-and-expiry). Never replay a `running` claim. |

Exiting `serve(..., tasks=tasks)` calls `await tasks.shutdown()` automatically. Stop external scheduling first. If managing the scheduler separately, call `await tasks.shutdown(timeout=5)` on its event loop. The wait defaults to five seconds and accepts zero to thirty seconds. New requests receive `-32000` and new `run` calls raise `tools.compat.tasks.Draining`. Repeated shutdown waits are safe. Create a fresh `Tasks` instance to resume after the old one has stopped.

A `TimeoutError` from shutdown means work may still own the database or a process. Keep the event loop and database available, investigate the worker and wait again. Do not start a replacement executor while cleanup is outstanding. A disconnected HTTP caller can leave an admitted database operation in progress. The host continues tracking it. Use the asynchronous dispatch path for managed requests and keep synchronous policy callbacks short.

The worker has a shared 30-second startup and execution deadline. The host checks its claim about every 100 ms while waiting, subject to scheduling and storage latency. The shutdown budget covers the host's wait for deferred work. It cannot force arbitrary blocking code to stop or bound the entire HTTP server teardown.

Run `python -m tools.compat "$runtime" --tasks` after [setup](#run-the-checks) to exercise the [four-worker drill](../tools/compat/cancellation.py) and restart drill. With `--peer` the compatibility report also records handler entries, stop markers and the number of reaped processes. These are synthetic local checks.

### Recovery and expiry

Stop the old executor first. Reopen the same private database with the same issuer, resource, subject and tool definitions. Opening the database never starts work. Use `await tasks.recovery()` in the trusted scheduler to inspect unexpired handles, internal stages, generations and UTC expiry times in milliseconds. This snapshot omits tool arguments, answers and results. Keep handles private. There is no public listing method.

When ready to resume queued work, pass the observed generation into the claim. The store checks it under the same write lock that changes the stage.

```python
from tools.compat.store import Conflict, Missing
from tools.compat.tasks import Draining, WorkerBusy

async def resume_queued(tasks, factory):
    for entry in await tasks.recovery():
        if entry.stage != "queued":
            continue
        try:
            await tasks.wait_for_capacity()
            await tasks.run(entry.task_id, factory, generation=entry.generation)
        except (WorkerBusy, Draining):
            return  # End this pass. The store retains unclaimed work.
        except (Conflict, Missing):
            continue  # Another transition or expiry won. Leave this entry alone.
```

| Internal stage | Host action |
| --- | --- |
| `queued` | Schedule that generation once. The host rechecks authorization. If the current policy requires more approvals than the stored operation specified, the task fails before worker startup. |
| `input_required` | Let the same identity poll for outstanding keys. Preserve partial answers. A final approval creates a new queued generation. |
| `running` | Treat the outcome as unknown even if the host stopped. Never requeue it. Check an independent operation receipt before reconciliation. |
| `completed`, `failed`, `cancelled` | Read the recorded outcome until expiry. Do not dispatch again. |

For a verified running outcome use `store.reconcile(owner, entry.task_id, entry.generation, result=tool_result)` or supply `error=rpc_error` instead. A changed generation, cancellation or expiry blocks that write. Without evidence, leave the claim alone. Expiry frees space even for running claims. It cannot undo an external effect or establish that a retry is safe. Use separate operation receipts for side effects. SQLite alone cannot guarantee exactly-once execution.

The existing `pending(owner)` view still lists queued and running generations. The [queue upgrade](#schedule-the-oldest-ready-task) preserves this view. Before rollback, stop submissions and drain or expire work on the matching host. Keep a backup separate from the live database. Row deletion does not securely erase storage or backups.

Run `python -m tools.compat "$runtime" --tasks` with the [HTTP dependencies](#run-the-checks) to repeat the [six-host drill](../tools/compat/recovery.py). Add `--peer` with the peer dependencies to save aggregate counts in `build/compat-evidence.json`. Only the store clock advances artificially. The protected HTTP requests, SQLite rollback after process exit and packaged Rattle workers are real.

## Connect a legacy peer

Configure the old client to launch this command from the extracted source directory. Use absolute paths in host configuration. Standard output carries protocol messages only.

```sh
python3 -m tools.compat "$runtime" --legacy-stdio
```

The adapter handles `initialize`, `notifications/initialized`, ping, `tools/list` and `tools/call`. It translates to an isolated modern worker with fresh metadata. EOF closes the session. For an outbound connection use `legacy.Client(factory)` and await `connect("2025-11-25")`. The default is pinned modern. Explicit `connect("auto")` probes discovery before any effect and starts a fresh process for legacy negotiation on bounded silence or an unrecognized probe error. Recognized modern errors stay modern. No replay of submitted calls. HTTP status classification is tested separately. Legacy HTTP transport is outside this preview.

## Revision and evidence

Review the [pins](../tools/compat/pins.json) independently on upgrades. Compare the [extension model](https://modelcontextprotocol.io/extensions/overview), [pinned Tasks contract](https://github.com/modelcontextprotocol/ext-tasks/blob/09781e83a0ff0367b7df591ceb21ad9562d0e229/specification/2026-07-28/tasks.md), [modern version selection](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) and [legacy lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). The [verification record](verification.md) separates local tests, interoperability and the stock proof. These profiles remain experimental.
