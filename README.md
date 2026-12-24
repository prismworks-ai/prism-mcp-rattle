# Prism MCP Rattle SDK

**Which tool calls can reach your code?**

Build an [MCP](https://modelcontextprotocol.io/specification/2026-07-28) client or server in [Rattle](https://github.com/anthropics/rattle). Define a tool, check its inputs and inspect the rule that decides whether its handler can run.

[Download preview.23](https://github.com/prismworks-ai/prism-mcp-rattle/releases/tag/v0.1.0-preview.23) · [Get started](docs/setup.md) · [Review coverage](docs/stability.md) · [Contribute](CONTRIBUTING.md) · [Apache-2.0](LICENSE)

> **Research preview.** Use synthetic inputs in an isolated environment. On the frozen MCP 2026-07-28 [HTTP suite](docs/conformance.md), preview.23 passed **32 of 32 client scenarios** and **37 of 37 server scenarios**. These measurements cover synthetic fixtures with skipped checks and one [server warning](docs/conformance.md#input-retry-controls). See [the results and limitations](docs/stability.md#external-conformance-results). Rattle is an unmaintained research preview with known soundness gaps. This is an independent PrismWorks project.

Preview.23 adds an opt-in [first-in, first-out Tasks scheduler](docs/compatibility.md#schedule-the-oldest-ready-task). New arrivals cannot pass older eligible work. The host measures queue delay and skips expired or cancelled jobs. [Verify and extract both archives](docs/preview.md#verify-and-run-the-prebuilt-demo) to run the protected scheduling, [overload](docs/compatibility.md#worker-limits-and-overload), [shutdown](docs/compatibility.md#cancellation-and-shutdown) and [recovery](docs/compatibility.md#recovery-and-expiry) drills. The [optional Tasks server](docs/conformance.md#optional-tasks) passed all 44 checks across nine scenarios. Tasks stays disabled on the core server.

The [schema alignment guide](docs/schema/README.md#reference-differences) explains the 41 reviewed differences between the pinned TypeScript and JSON Schema references and how to export a derived schema for validation.

## What the proof covers

For the stock example, a successful [checked decision](docs/verification.md) preserves the exact catalog key and SKU approved by the host. Change a guard and see the compiler reject the weakened contract. The [server tests](docs/server.md) observe actual handler entry separately. Parsing, identity, authorization policy and external effects are outside the theorem.

The SDK includes [typed tools](docs/catalog.md), [resources, prompts and completion](docs/primitives.md), [pagination](docs/pagination.md) and [input and subscriptions](docs/interactions.md). Use stdio or try the optional [loopback HTTP host](docs/remote.md). The [TypeScript peer tests](docs/peer.md) exercise both directions.

## Try the prebuilt example

Download the two named archives and `SHA256SUMS` from the [release](https://github.com/prismworks-ai/prism-mcp-rattle/releases/tag/v0.1.0-preview.23). [Verify the checksums](docs/preview.md#verify-and-run-the-prebuilt-demo) and extract the Linux amd64 archive. Run the following in the extracted runtime directory with Python 3.10+ and Docker.

```sh
python3 -I launch.py --check
python3 -I launch.py --demo
```

The demo checks six exchanges including seven units for SKU `A17` and rejection of numeric SKU `17`. The archives are unsigned. The prebuilt path needs no Rattle compiler or Node.js.

## Build your first stock app

After [Docker setup](docs/setup.md), run these commands from the source root. The [developer kit](docs/developer-experience.md#build-a-local-app) copies a self-contained project into a new directory. No credentials or npm install are needed for these steps.

```sh
python3 tools/kit.py doctor
python3 tools/kit.py new build/stock-demo
cd build/stock-demo
python3 dev.py test
python3 dev.py explain stock.lookup '{"sku":17}'
python3 dev.py client
```

Expect one handler entry for three attempts. The dry run explains the invalid SKU without dispatch. The client command runs a real stdio pair. See the [starter guide](starter/README.md) to add another tool, inspect generated contracts or try the official TypeScript client.

## Quickstart with Docker

**[macOS](docs/setup.md#macos) · [Linux](docs/setup.md#linux) · [Windows with WSL 2](docs/setup.md#windows)**

Use Python 3.10+ and a running local Docker engine that can run `linux/amd64` containers. The first run pulls a [pinned community compiler image](toolchain.json) of about 4 GB unpacked. No local Rattle installation is needed.

From the repository root, run these commands in Terminal, a Linux shell or your WSL 2 distribution.

```sh
python3 tools/verify.py --doctor
python3 tools/verify.py
python3 tools/api_docs.py
```

Expect `hello` from the compiler check, then `interactions: ok`, `pagination: ok`, `primitives: ok`, `client: ok`, `catalog: ok`, `server: ok`, `wire: ok`, `framing: ok`, `stock: ok`, `Draft 2020-12: 1518 validation cases passed`, `JSON probe: 72 cases passed`, `Protocol probe: 220 cases passed`, 22 stdio scenarios plus truncated EOF rejection, six supervised client scenarios, a compiler rejection of permit reuse and 17 rejected mutations of [the stock rules](src/stock.rt). Open `build/api/index.html` to see the contract and `build/evidence.json` for the hashes. See the [setup guide](docs/setup.md) for prerequisites, [expected output](docs/setup.md#check-your-setup) and [troubleshooting](docs/setup.md#troubleshooting).

For a quick edit and test cycle, run `python3 tools/verify.py --example`. It checks the contracts and executes the examples once. Run the full suite above to refresh the evidence.

## Start with one tool

Run `python3 tools/client.py` to [call two tools from Rattle](docs/client.md). Docker starts both processes, checks the returned units, denial and [eleven resource, prompt and completion requests](docs/primitives.md), then tests cancellation, timeouts and cleanup.

Run `python3 tools/serve.py` from this directory. The [server walkthrough](docs/server.md) includes a copyable request and expected response. The launcher compiles in Docker at startup.

In the [runnable example](src/catalog_demo.rt), `stock.lookup` requires a string SKU. The number `17` fails validation before policy or handler entry. For the approved SKU `"A17"`, the host policy checks the key and value using [`decide_stock`](src/stock.rt). A single-use permit then calls the registered handler and checks the result of seven units.

[Register your own tool](docs/catalog.md) with [Draft 2020-12 contracts](docs/json-schema.md). Describe nested records, arrays, local references and exact decimal bounds. Use `schema::Schema` independently to check JSON before sending it. The separate [protocol probe](docs/protocol.md#implemented-wire-checks) checks admission on synthetic messages and stops before invocation.

Read the [wire examples](docs/examples/stock.json) and [walkthrough](docs/developer-experience.md). The [verification plan](docs/verification.md) explains how to check the difference between rejecting a request and executing it and then returning an error.

## Where to start

| Goal | Read |
| --- | --- |
| See the project scope and demonstration | [Project overview](docs/project-overview.md) |
| Inspect the 21 method names or regenerate the Rattle descriptors | [Schema inventory and generation](docs/schema/README.md) |
| Verify both directions with the official TypeScript SDK | [Peer test and expected outcomes](docs/peer.md) |
| Build or inspect the preview archives | [Packaging and verification](docs/preview.md) |
| Pick up the next work item | [Implementation plan and next priorities](docs/implementation-plan.md#next-priorities) |
| Register a query, defer a tool or connect a legacy peer | [Optional compatibility](docs/compatibility.md) |
| Design a client, server or extension | [Architecture and decision record](docs/architecture.md) |
| Check feature scope, errors and revision behavior | [Protocol design](docs/protocol.md) and [schema provenance](docs/schema/README.md) |
| Review a correctness claim | [Proof targets, threats and evidence](docs/verification.md) |
| Build locally or plan a rollout | [Build, deployment and operations](docs/operations.md) |

## Contribute

Try the tutorial on your platform, reproduce a conformance failure or propose a test for a dispatch rule. Read [CONTRIBUTING.md](CONTRIBUTING.md) and our [code of conduct](CODE_OF_CONDUCT.md). Use [issue forms](https://github.com/prismworks-ai/prism-mcp-rattle/issues/new/choose) for public reports and [SECURITY.md](SECURITY.md) for private vulnerability reporting.

## License

Original PrismWorks material is licensed under [Apache-2.0](LICENSE). Commercial use is royalty-free for everyone under the license terms. The upstream MCP reference, generated data and third-party material have [separate notices](NOTICE.md).
