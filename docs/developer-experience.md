# Developer experience

To try the packaged demo with Python and Docker, follow [the preview guide](preview.md). For source development start with [Docker setup](setup.md) and [make a call over stdio](server.md). Run `python3 tools/client.py` to [call the stock server from Rattle](client.md). The check below independently validates the wire fixtures.

## Explore the contract today

Run `python3 tools/verify.py --example` from the repository root. Look for `client: ok` and `catalog: ok` from the [local tutorial and catalog tests](catalog.md). Then expect `JSON probe: 72 cases passed` and `Protocol probe: 140 cases passed`. The [probe](wire-decisions.md) round-trips each request and expected response independently, including the numeric and string IDs. The [protocol probe](protocol.md#implemented-wire-checks) also checks that the string ID `"3"` stays distinct from `3`, the unsupported version produces the expected error and only the permitted stock case receives a permit. The separate static check below compares message shapes with the JSON Schema.

Open [stock.json](examples/stock.json). Each case is independent. Only `request` and `expected` are wire messages. The fixture supplies `policy` separately and records the expected invocation count in `handlerEntries`. The static checker validates those expectations. The [stdio harness](../tools/server_cases.py) measures actual handler entries separately on stderr in test mode. All seven fixtures run against fresh processes. The array groups synthetic test cases and must never be sent as a JSON-RPC batch.

| Case | Expected behavior |
| --- | --- |
| discover | The default fixture advertises only tools. The [extended server](primitives.md) advertises resources, prompts and completion too. A caller may skip this step. |
| list | One definition carries input and output schemas with private, immediately stale cache hints. |
| valid | `"3"` stays a string. The handler returns seven units. |
| invalid-argument | Integer `17` fails the string contract. The tool result offers a correction without entering the handler. |
| unknown / hidden | Both return the same public error. An observer can inspect the local policy decision. |
| unsupported-version | The server includes the requested version and supported set in the error. |

From the project root, run this check with `curl` and `uv`. It downloads the [pinned JSON Schema](schema/README.md) to a temporary directory and uses an isolated Python dependency. The checker verifies both file digests before using the definitions.

```sh
workdir="$(mktemp -d)" &&
curl -fsSL https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28/schema.json -o "$workdir/schema.json" &&
uv run --no-project --with jsonschema==4.25.1 python docs/examples/check.py "$workdir/schema.json"
```

For offline use with Python 3 and `jsonschema` 4 already installed, pass a saved copy to `python3 docs/examples/check.py /path/to/schema.json`. Expect seven passing pairs. This checks message shapes and selected example invariants. The Docker suite separately checks 22 stdio scenarios and truncated EOF. [Run the optional TypeScript peer suite](peer.md) to exercise both the Rattle server and client with the official SDK. The fixture checker cannot establish that a handler ran.

## Build a local app

Use a prepared [Docker environment](setup.md) and run these commands from the public source directory. Use a fresh destination for each scaffold. The [generator](../tools/kit.py) refuses existing directories, copies a source snapshot and keeps the SDK checkout out of the running container. The starter can move to another directory or machine.

```sh
python3 tools/kit.py doctor
python3 tools/kit.py new build/stock-demo
cd build/stock-demo
python3 dev.py test
```

The diagnostic shows host and engine architecture, project volume free space, Docker CPUs and memory, the Linux amd64 image and compiler pins, the AVX2 flag and a proved compiler smoke run. Translation can work even when the flag is absent. Use the actual build as the deciding check. For a compiler-free server demo, choose the [prebuilt runtime](preview.md). It cannot build or edit a starter.

The first test compiles the vendored SDK and stock app. Look for `stock.lookup success, invalid input and denial passed` and `1 handler entry verified`. The host checks handler key and attempt number on stderr. A numeric SKU returns a corrective error and an unapproved string receives `-32602`. Neither may enter the handler.

### Explain a decision

Run from the new project directory. Use only synthetic inputs. Omit the JSON argument to read stdin.

```sh
python3 dev.py explain stock.lookup '{"sku":"A17"}'
python3 dev.py explain stock.lookup '{"sku":17}'
python3 dev.py explain stock.lookup '{"sku":"A17"}' --identity untrusted
```

The [explainer](../starter/demo.rt) looks up the definition, decodes the JSON using the SDK schema plan and evaluates the same closed grant predicate with a synthetic identity. It reports the stage, field path and outcome. The examples return `would-allow`, `type (expected string)` and `denied`. It never calls a handler, consults an external policy service or produces a permit. The explanation is local, so it can distinguish a missing tool from a denied tool. Keep it off the wire.

### Run two clients

For the optional official TypeScript client install Node.js 22+ and npm in the same shell and run the first two commands. The last command needs only Docker and Python.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm test
python3 dev.py client
```

Both clients discover and list the tools, execute an approved call, check an invalid SKU and observe a denial. The Rattle client rejects invalid input locally. The TypeScript client sends it for correction. Both tests verify independent entry markers. For an external local MCP host, set the working directory to the project, executable to `python3` and argument vector to `["dev.py", "serve"]`. Stdio exposes a synthetic principal. There is no authentication.

### Add a second tool

```sh
python3 dev.py add stock.reserved --sku B42 --units 2
python3 dev.py inspect
python3 dev.py test
python3 dev.py client
```

The two-tool run must observe exactly two handler entries. Repeat `npm test` if installed. Edit `tools/stock.reserved.json`, for example change `units` to 3, then rerun the tests. The [definition generator](../starter/definitions.py) derives a typed adapter to [the shared handler](../starter/app.rt), registry entry, schema-based list response, example arguments, expected output and review obligations from one definition. The source and toolchain digests invalidate cached builds. An unsupported `pattern` in the SKU schema fails before an older executable can run. The [starter guide](../starter/README.md) lists the supported stock template limits. Use the [catalog](catalog.md) for other scalar records.

The [source and schema tests](../tools/test_kit.py) check that changes to a grant, output or supported bound update generated fixtures and their digest. `inspect` emits human review obligations and a digest for each definition. The generated stock tools are explicitly unproved. Compiling with `--proved` checks the existing attached contracts only. It does not derive new theorems for the synthetic policy or handlers.

### Use the in-memory assertions in another app

The SDK exports [`testing::call` and `testing::Expect`](../src/testing.rt). These assertions send one call through an idle server driver. Use a synthetic policy and safe test handlers because permitted calls actually execute. The [compiled example](../src/server_demo.rt) exercises these three assertions.

```rust
testing::call(&mut driver, "stock.lookup", r#"{"sku":"A17"}"#, Expect::Output(r#"{"units":7}"#));
testing::call(&mut driver, "stock.lookup", r#"{"sku":17}"#, Expect::ToolError);
testing::call(&mut driver, "stock.lookup", r#"{"sku":"B42"}"#, Expect::Protocol(-32602));
```

The helper accepts a nested structured object using [JSON equality](json-schema.md), a tool error or an exact protocol error code. It panics on mismatch. Instrument the handler separately when the entry count matters. Use the [client driver](client.md) for concurrent or progress-aware transport testing.

### Rehearse from scratch

Run `python3 tools/onboarding.py --with-peer` from the SDK source root. Omit `--with-peer` to skip npm and the TypeScript client. The [rehearsal](../tools/onboarding.py) creates a disposable project in a path containing spaces, measures setup separately from the first passing in-memory run, exercises dry runs including duplicate keys, tests both catalogs and checks the unsupported-rule diagnostic. [Verification notes](verification.md) record the tested environment and scope.

## Future API sketch

The following is pseudocode, deliberately independent of compiler syntax.

```text
lookup = Tool("stock.lookup")
    .input(record(sku = string(1..32), extraFields = reject))
    .output(record(units = integer(min = 0)))
    .policy("inventory.read")
    .handle((context, input) => inventory.lookup(input.sku))

server = Server("stock-demo", "0.1.0")
    .register(lookup)
    .authorize(localExamplePolicy)
    .freeze()

test = InMemory(server, syntheticInventory)
test.call("stock.lookup", {sku: 17}).expectToolError().expectEntries(0)
server.serve(Stdio())

client = Client.connect(StdioProcess(executable, args), modernOnly)
answer = client.call(lookup.contract, {sku: "A17"}, deadline)
match answer
    success(value)    -> display(value.units)
    toolError(detail) -> askForCorrection(detail)
    needsInput(step)  -> requestConsentOrDecline(step)
    protocol(error)   -> explain(error)
    transport(status) -> reconcileIfUncertain(status)
client.close()
```

Server and client run separately. A client can import a contract without importing the handler. Dynamic callers can use discovered names and JSON values with the same runtime gates. An optional low-level API exposes typed frames for transport authors. No public raw-dispatch shortcut.

## Ergonomics that matter

- Require explicit policy selection at startup. Offer an explicitly named local demo policy restricted to the sample. Keep the default protected profile closed when identity or policy is missing.
- A handler sees typed input, a minimally scoped host context, cooperative cancellation, deadline and progress sink. Raw credentials and mutable catalog internals stay out.
- Return typed failures with stage, stable reason, retry guidance, safe field path and operation reference. Example diagnostic: `InvalidToolInput at /arguments/sku — expected string, received integer. Handler skipped.` Suppress raw values.
- A dry-run facility evaluates a synthetic request with a fake identity and pure policy. It cannot invoke handlers, call external policy systems, produce a reusable permit or authorize a future request.
- Give users one short path per task in the documentation. Maintain tested recipes for local tools, typed clients, resources, prompts, pagination, consent, subscriptions, authenticated HTTP, extensions, upgrades and incident diagnosis. Label every recipe with its tested revision and profile.
- Include a reference app without hidden services. Test the tutorial on a clean machine, track time to first passing call separately from setup, and require a second contributor to reproduce it.
