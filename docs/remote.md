# Streamable HTTP on loopback

Use this optional Python host to connect a Rattle client or server to MCP `2026-07-28` over HTTP. The Rattle application still validates each operation and owns dispatch. The host supplies HTTP, TLS and identity checks. All examples bind to `127.0.0.1` and use synthetic data. Keep the ports private. The demo issuer approves test requests automatically. The [optional Tasks host](compatibility.md#defer-a-tool) adds durable polling to a protected listener. It requires a separate store and explicit scheduler.

## Run the protected example

Start from the [source package and matching extracted Linux runtime](preview.md). Verify both before running code. The commands below assume the two extracted directories are siblings and the working directory is the source root. On macOS and Linux use a terminal. On Windows run inside WSL 2. Use [Docker with Linux amd64 support](setup.md), Python 3.11 or newer with venv and pip, and an isolated checkout. The HTTP dependencies are optional. The ordinary SDK quickstart remains standard library only.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r tools/remote/requirements.txt
runtime="../prism-mcp-rattle-0.1.0-preview.23-linux-amd64"
python -I "$runtime/launch.py" --check
python -m unittest tools.remote.test_remote
python -m tools.remote "$runtime"
```

The first install fetches pinned packages. Docker may pull the pinned Alpine image. Rattle runs in isolated containers without network access. The Python process opens temporary loopback ports. No external account, token, certificate installation or browser is needed.

Expect a runtime hash, a successful Rattle walkthrough, a stopped handler, a protected interaction, an overload and failover drill, and a stock-only restart. A failed check exits nonzero. The [fixture](../tools/remote/fixture.py) creates a temporary CA, server certificate and signing key. Never reuse that fixture for real authentication.

### Check both official peers

With Node.js 22+ and npm installed, run the following in the same shell.

```sh
npm --prefix tools/peer ci --ignore-scripts --no-audit --no-fund
python -m tools.remote "$runtime" --peer
```

This repeats the boundary tests and walkthrough, adds two official SDK 2.6.0 checks and writes `build/remote-evidence.json` on success. The [TypeScript client](../tools/peer/remote.mjs) receives two input rounds, a narrowed filter and graceful subscription close. The [TypeScript server](../tools/peer/remote-server.mjs) emits progress, observes a Rattle client disconnect and handles fresh discovery. These fixtures run on plain loopback. The TLS exercise uses Rattle on both ends. The report records source and executable digests and installed library versions. Re-run after changes. It is separate from the [stdio peer report](peer.md).

## Try a request by hand

Use the activated shell and runtime variable from above.

```sh
python -m tools.remote "$runtime" --serve --port 8765
```

Only `--serve` starts a persistent, **unauthenticated** local example. Any process with access to the loopback port can call the synthetic catalog. Omit `--port` to get an available port. Use the printed URL in a second terminal.

```sh
curl -i http://127.0.0.1:8765/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2026-07-28' \
  -H 'Mcp-Method: tools/call' \
  -H 'Mcp-Name: stock.lookup' \
  --data-binary '{"jsonrpc":"2.0","id":"example","method":"tools/call","params":{"name":"stock.lookup","arguments":{"sku":"A17"},"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}}}'
```

Expect HTTP 200 and seven units. Change only `Mcp-Name` to `stock.reserved` to see HTTP 400 with `-32020`. Stop with Ctrl+C. The loopback server rejects alternate Host or Origin values. It has no CORS or proxy configuration.

## Plug in your own Rattle program

The [runner](../tools/remote/__main__.py) uses the packaged binary for reproducibility. The same host interfaces accept your own bounded stdio program. Use a fixed executable and trusted arguments. Keep credentials out of argv and the worker environment. Set the Rattle driver’s principal and permissions to match the subject accepted by the host. A pool must serve only one fixed policy, principal and catalog.

```python
from tools.remote.client import Remote
from tools.remote.server import serve
from tools.remote.workers import Pool, Worker

async def local_pair(server_argv, client_argv):
    pool = Pool(lambda counts: Worker(server_argv, counts=counts), capacity=2)
    async with serve(pool) as base:
        await Remote(base).bridge(Worker(client_argv))
```

Use `Driver::serve_stdio` in the Rattle server and `Client::stdio` in the client. A custom executable inherits host process privileges. Supply your own sandbox and supervisor. For TLS supply both `tls` and `policy` to `serve`. Use the [login and policy interfaces](../tools/remote/auth.py) with trusted origin pins and a pre-registered client. Pass the approved callback to `Login.finish` once, then construct a fresh `Remote` with the verified TLS context and token. Host applications own consent, user-agent isolation and callback delivery. Never pass an arbitrary URL from a peer into this configuration.

## What crosses the boundary

1. The [client](../tools/remote/client.py) opens one POST per message. It requests JSON and request-scoped SSE and rejects redirects, compressed responses, unrelated events and truncated streams. Each call keeps its own ID. Stdio cancellation closes that request. No tool call is retried automatically.
2. The [HTTP edge](../tools/remote/server.py) checks the literal Host and any Origin, authenticates the protected endpoint, limits body reads, rejects duplicate JSON members and validates mirrors. A request missing [required metadata](https://modelcontextprotocol.io/specification/2026-07-28/basic) returns HTTP 400 and `-32602` before worker selection. With valid metadata, missing, extra or mismatched mirrors produce HTTP 400 and `-32020`. An unsupported revision gives 400 and `-32022`. Unknown RPC methods return 404 and `-32601`. Accepted notifications return an empty 202 and have no effects. GET on `/mcp` returns 405.
3. [Mirrors](../tools/remote/wire.py) derive from the request body. For annotated tools supply `schemas` keyed by tool name at setup. Match the exact input schema and member order of the Rattle registration with only `x-mcp-header` added. The edge checks this on listing. Direct callers must preload matching schemas or list first. A discovered client excludes malformed annotations, consumes valid annotations and passes the validation schema to Rattle. Nested static property paths, strings, safe integers, booleans, absent values, nulls and UTF-8 Base64 sentinels are covered. Never mirror secrets. Headers can appear in intermediary logs.
4. Only the JSON message reaches the worker. After parsing, the host flattens physical line breaks and preserves number tokens. An HTTP bearer token is never copied to MCP metadata. A progress notification, requested log message or subscription acknowledgement selects SSE. The final JSON-RPC response ends the stream. Disconnect requests cooperative cancellation. Reconcile any uncertain effects before issuing new work.

## Custom header values

Use [MCP Streamable HTTP value encoding](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http#value-encoding). For example, `Hello` in the body matches `Mcp-Param-Region: =?base64?SGVsbG8=?=`. The marker is case-sensitive. A prefix without a closing `?=` is literal text and must match the body as written. Values with a complete wrapper must decode to UTF-8. This adapter requires canonical Base64, including correct padding and zero unused bits, across supported Python versions. Missing, mismatched and malformed mirrors return HTTP 400 with `-32020` before any worker starts. Keep mirrored fields free of secrets.

See the [external conformance results](stability.md#external-conformance-results) before relying on this profile. Use `--serve-conformance` only for the [dedicated synthetic suite](conformance.md). The default `--serve` continues to expose the paged stock catalog. The [client suite](conformance.md#run-the-client-scenarios) adds a separate synthetic HTTP authorization host for the referee. Its automatic consent and plain HTTP exchanges are restricted to test fixtures.

## Identity and failure recovery

The optional [FIFO scheduler](compatibility.md#schedule-the-oldest-ready-task) selects work for a single owner. The ordinary pool and [deferred workers](compatibility.md#worker-limits-and-overload) have independent limits. With both defaults, a host can run four ordinary and four deferred workers. When `serve` owns a [Tasks host](compatibility.md#cancellation-and-shutdown), exiting the context stops deferred work as well as the ordinary worker pool. Explicit `tasks/cancel` records a client decision. HTTP disconnect and host shutdown leave the durable outcome to the store.

The [protected profile](../tools/remote/auth.py) pins one loopback issuer, one resource, one public client, one subject and `stock.read`. It uses resource-specific protected-resource metadata, authorization-server metadata with OpenID fallback on 404, a registered HTTPS callback, Authlib S256 PKCE, single-use state, issuer echo and a resource indicator. Discovery accepts the configured endpoint paths only. PyJWT verifies RS256 access tokens with a pinned public key, token type, issuer, exact audience, lifetime, subject, client and scope checks. No dynamic registration, refresh, automatic key rotation, revocation feed, external issuer or multi-tenant routing is included. Replace connections and pools when changing credentials or policy.

| Resource | Research limit and behavior |
| --- | --- |
| Ingress | Eight concurrent body reads, five seconds each. 32 KiB header budget, 1 MiB JSON, 65,536 values. Individual mirrored values up to 4,096 encoded characters. |
| Work | Four active calls and four total workers by default. A host may add `continuation_slots` to the total, up to eight workers including active, held and closing children. The active limit still applies to retries. When full, wait up to three seconds for one retiring child or reclaim the oldest idle cursor. A waiter never shares a closing child with another waiter. Return 503 on overload. Each operation has up to 30 seconds, bounded by token expiry. |
| Continuations | A cursor or input request keeps its own worker, capped at 60 or 120 seconds respectively and by original credential expiry. The [Rattle limits](interactions.md) can expire earlier. An evicted cursor returns `-32602`. Restart listing and discard the partial snapshot. A pending `requestState` stays with its owner and is never evicted to make room. |
| Output | 256 frames and 4 MiB per SSE exchange. Two seconds per server write. Client reads time out after 15 seconds of inactivity. An incomplete stream fails the operation. |
| Teardown | Two seconds for cooperative worker close before terminating the child. Keep an external supervisor for process trees, Docker outages and uncooperative code. |

[Replicas](../tools/remote/workers.py) route new work between two independent worker pools under one HTTP host. The drill caps each pool at one slot, admits two concurrent input requests, rejects ten more, retires one pool and rejects the orphaned retry. Fresh discovery succeeds on the remaining pool. To roll back, stop ingress, drain or cancel workers, discard continuations and restart the previous verified stock configuration. Reconnect and list again. This tests one-host recovery. Multi-host failover, reverse proxies, real identity infrastructure and sustained-load qualification remain open.

See the dated [Streamable HTTP contract](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http), [authorization requirements](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization) and [verification boundary](verification.md). The HTTP checks are executable evidence. The stock proof covers the decoded admission decision only.
