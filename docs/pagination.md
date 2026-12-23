# Page through a catalog and reuse fresh results

A list response can contain more work. For MCP `2026-07-28` the server chooses the page size. The client follows the exact [opaque cursor](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/pagination) in `nextCursor`. An empty string is valid. Only an absent field ends the walk.

## Start with one private session

Create one `Client` and one `Driver` per connection and authorization context. Use a fresh pair when the endpoint, tenant, principal, credentials or registry changes. Do not pool clients across tokens. The SDK cannot detect credentials changed behind a custom transport. Even a peer's public results stay local to the client.

The server defaults to 64 entries per page, a 60-second cursor lifetime and private freshness of zero. For a stable synthetic catalog the [executable example](../src/paging_tests.rt) configures one entry per page, a 60-second cursor lifetime and up to 30 seconds of freshness before the first request.

```rust
let mut driver = driver.with_paging(1, 60000, 30000).unwrap();
let mut client = Client::new();
let first = client.fetch(Query::Tools(None), 5000).unwrap();
```

Use `client::{Client, Fetch, Query, Reply}`. Pass a [configured driver](server.md) and a [client](client.md) on opposite ends of the same transport. The example uses in-memory frames. Each timeout applies to a single request. Set your own deadline for the whole walk.

1. Match `Fetch::Hit(reply)` immediately. No ID or frame was allocated. For `Fetch::Pending(id)`, deliver frames normally and match the terminal event for that ID.
2. On `Reply::Page(items, next)`, process `*items` as a regular `Reply::Tools` or `Reply::Answer`. Pass `next` unchanged to `client.fetch(next, timeout_ms)` and repeat. Keep partial results local until the walk succeeds.
3. On a plain `Tools` or list `Answer`, include this final page and finish. Never infer completion from an empty or short array. Select tools by exact name.
4. On `Stale`, a rejected cursor, mixed scopes, duplicate identities or a loop, discard the partial collection. For a fresh snapshot start without a cursor. Limit restarts. A client never automatically retries an operation.

The [paired stdio example](../src/client_demo.rt) expects exactly two pages from the test profiles. It starts with the ID from `client.list(5000)`. Its `reply` helper waits for a single outstanding request. Both pages must arrive on the wire because the test server advertises zero TTL.

```rust
let Reply::Page(page, next) = reply(client, id).unwrap() else { panic!("expected first page"); };
let Reply::Tools(mut tools) = *page else { panic!("expected tools"); };
assert_eq!(tools.len(), 1);
let Fetch::Pending(id) = client.fetch(next, 15000).unwrap() else { panic!("expected continuation"); };
let Reply::Tools(last) = reply(client, id).unwrap() else { panic!("expected final tools"); };
assert_eq!(last.len(), 1);
tools.extend(last);
```

For other servers loop over `Page`, accept local hits and handle errors explicitly. Other servers can send any number of pages up to the client's limit.

## Choose a lookup

| Query | Identity within this client | Server order |
| --- | --- | --- |
| `Query::Discover` | Discovery | Single result |
| `Query::Tools(None)` | Tools and exact cursor | Tool name |
| `Query::Resources(None)` | Resources and exact cursor | URI |
| `Query::Templates(None)` | Templates and exact cursor | URI template |
| `Query::Prompts(None)` | Prompts and exact cursor | Prompt name |
| `Query::Read(uri)` | Exact URI including query and fragment | Single result |

`fetch` opts into [MCP caching](https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching). The ordinary `list`, `discover` and `request` methods always submit new work. A new first page discards the previous walk for that method. Use these methods to force refresh. A second cache-aware request for the same list or read key while one is in flight returns `Busy`. When other stdio requests are pending, the client can bypass a hit so that pending events remain in order.

Only validated complete results qualify. A `ttlMs` hint must be a nonnegative whole number of milliseconds within the unsigned 64-bit range. Values such as `1e3` and `1000.0` are valid. Local retention is capped at one day. Errors, multi-round inputs, calls, rendered prompts and completions never enter the cache. Freshness starts at receipt using the monotonic clock. A zero TTL or an expired page causes another request on demand. A refreshed page discards the suffix that depended on it. The pinned decoder requires a valid scope and nonnegative integer TTL. Malformed hints fail validation. Unrepresentable durations receive no reuse. Hits revalidate the saved response against the original request.

## Invalidate on change

| Signal | Client action |
| --- | --- |
| `notifications/tools/list_changed` or `notifications/prompts/list_changed` | Clear the corresponding list and its cursor history. |
| `notifications/resources/list_changed` | Clear resources, templates and reads. |
| `notifications/resources/updated` | Clear all reads to cover parent and sub-resource relationships across URI schemes. |
| `client.invalidate()` | Clear all queries and cursors. Earlier affected replies resolve with `Error::Stale` and cannot refill the cache. |

Deliver notifications to `receive` on custom transports. The stdio client processes them during event delivery and drains queued messages before idle cache hits. Only [acknowledged, matching subscription events](interactions.md) trigger notification invalidation. Uncorrelated updates are ignored. On policy changes call `driver.invalidate()` to retire handles and reject old queued list and read deliveries. Invalidate affected clients independently. A server cannot recall data already delivered. Keep TTL at zero if prompt revocation matters or changes cannot be propagated. Authorize every action independently of listing or cache state.

## Bounds and failure behavior

- Registries hold up to 64 items per collection. The server orders visible entries by exact string value. It rechecks visibility before each page. Only `_meta` and `cursor` are accepted as list parameters. Unsupported filters and invalid, expired or foreign handles return `-32602`.
- Each driver holds at most one snapshot per list. Opaque handles use 24 random bytes from `/dev/urandom` in the supported Linux runtime. Failure to obtain randomness fails the request. Handles remain stable within that snapshot. Only the server interprets them.
- `with_paging` accepts 1–64 entries, cursor lifetime from 1 ms to one day and TTL from zero to one day. Paged hints respect remaining snapshot lifetime. Primitive hints also respect the earliest visible grant and request deadline. These hints do not enforce authorization on a remote client.
- Clients accept at most 64 pages of 64 entries each per walk, with a 1 MiB budget for retained identities and cursor text per list. They retain up to 64 cache entries and 4 MiB of request and response text, evicting oldest entries first. The ordinary 1 MiB message limit still applies. Page size limits entries, so reduce it if large definitions exceed the frame budget.

## Upgrade or roll back

Update exhaustive matches for `Reply::Page` and `Error::Stale`. If a custom client sends a continuation from another driver, expect `-32602` even when the same names are visible. Log the method, page number and error category. Omit cursors, authorization data and result content. The cache and snapshots are memory-only. To roll back, restore the previous binaries on both sides, open fresh connections and restart each walk.

Run `python3 tools/verify.py --example` after [setup](setup.md) and look for `pagination: ok`. The [TypeScript peer matrix](peer.md) separately checks both directions over stdio. See [verification](verification.md#pagination-and-cache-checks) for the exact coverage.
