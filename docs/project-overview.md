# Why Prism MCP Rattle?

PrismWorks builds verification infrastructure for autonomous AI. This independent research project focuses on a question at the boundary between a model and a tool. **What must be true before the SDK invokes a handler?**

An MCP error alone cannot tell you whether a tool already ran. The stock example pairs a machine-checked rule about a dispatch decision with a separate integration test that observes handler entry. Each release should make both reproducible, including the cases they exclude.

## What you can run today

Follow the [Docker quickstart](setup.md) to run the research prototype and generate its API reference. The [preview guide](preview.md) also covers evaluating the packaged binary without the compiler.

- The [typed catalog](catalog.md) compiles tool schemas and binds one local invocation to the authorized handler and arguments. The tutorial checks the handler’s output.
- [Stock admission](verification.md) checks that a successful decision returns the exact catalog key and SKU approved by the host. The example supplies decoded fields in memory.
- The [wire probe](wire-decisions.md) tests line framing, JSON round trips and envelope classification. The [protocol checks](protocol.md#implemented-wire-checks) cover request metadata, version errors, typed IDs, results and selected stock admissions. The [schema generator](schema/README.md) inventories the dated reference and emits internal descriptors for discovery, tools, resources, prompts, completion and subscriptions.
- The [seven request and response pairs](developer-experience.md) run through the probe and can also be validated against the pinned schema. The [stdio server](server.md) executes these scenarios with independent handler-entry observations. The [TypeScript client and server suite](peer.md) exercises two tools with identical schema shapes, distinct handlers and different grants. The [Rattle client](client.md) exercises direct and discovered calls over supervised stdio.

- The [loopback HTTP demo](remote.md) adds protected requests, explicit approval rounds, subscriptions, cancellation and overload checks using the packaged Rattle drivers. A separate [conformance profile](conformance.md) runs the frozen HTTP server and client scenarios, including synthetic authorization.

## Developer workflow and remaining goals

- Define a tool once. Derive the advertised schema, argument decoder and typed handler input from that definition.
- Exercise the same handler in memory, over stdio and over Streamable HTTP. Keep credentials and policies in the host.
- Ask why a synthetic request was rejected without running a tool. Inspect a field path, rule ID and safe reason.
- Look up coverage by protocol revision, role, transport and feature. Follow the evidence to a test or theorem, including assumptions.

## First demonstration

Send [the stock example](examples/stock.json) to a local process. Use a handler counter observed independently of the response. Replace the SKU with a number and inspect the resulting tool error. Then change a dispatch condition in a disposable test copy. The proof should fail, even if the demonstration's happy path still works.

The [developer kit](developer-experience.md#build-a-local-app) creates an editable stock project with a local-only policy, an in-memory test, two stdio clients and a dry-run explainer.

The [next priorities](implementation-plan.md#next-priorities) cover input retries, JSON Schema and custom-header probes, followed by optional Tasks. The [schema review](schema/README.md#reference-differences) explains how the SDK handles all 41 differences between the pinned references. The [stability review](stability.md) records the current decision and migration steps. [Optional compatibility](compatibility.md) covers registered queries, deprecated features, Tasks and a legacy tools adapter. [Human input and filtered subscriptions](interactions.md) are opt-in. [Pagination and private caching](pagination.md) are available in the local preview. The [synchronous operations guide](primitives.md) covers content, resources, templates, prompts and completion. The [Draft 2020-12 profile](json-schema.md) is available for tool contracts and standalone checks. The end goal includes client and server libraries, optional adapters and reproducible verification reports. No online account should be required. The host still owns caller identity, access policy and effects. See [the evidence boundary](verification.md) before relying on any result.
