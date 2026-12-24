# Developer tooling and source documentation

The [stability review](stability.md) adds an offline declaration and wire matrix check. Run `python3 tools/stability.py` and `python3 tools/test_stability.py` from the source root when modifying the public API. The generated reference describes SDK declarations. Each optional host requires its own test report.

## Contributor checks

For protocol changes, follow the [schema review](schema/README.md#reference-differences). The schema test checks both pinned inputs and the 41 reviewed differences. A changed finding requires a new decision before regeneration. Use the [roadmap](implementation-plan.md#next-priorities) to identify the relevant conformance runs.

Start with the [Docker setup guide for macOS, Linux and Windows](setup.md). It covers the compiler smoke test, [catalog tutorial](catalog.md), stock example, negative controls and generated API reference. For a change to the tooling itself, also run these tests from the project root. They use only the Python standard library.

```sh
python3 tools/test_tools.py
python3 tools/test_kit.py
python3 tools/test_preview.py
python3 tools/test_stability.py
```

These tests cover HTML escaping, documentation drift, mutation isolation, failure classification, the JSON comparison logic, protocol reply and trace checks, and stale evidence. The [Draft 2020-12 runner](json-schema.md#reproduce-the-tests) checks the corpus digest and requires every verdict in order. The stdio oracle checks reply framing and independent handler markers. They also compare the tutorial schemas with the advertised stock fixture and check the diagnostic for attempted permit reuse. They do not launch Docker. The [static fixture check](developer-experience.md) and [schema regeneration tests](schema/README.md) are separate.

Run `python3 tools/onboarding.py --with-peer` for the [developer kit rehearsal](developer-experience.md#rehearse-from-scratch). The scaffold copies a fixed SDK module list and proof files from the checkout. The tests check generated sources, input validation, cache invalidation, handler observations and container isolation. `starter/package-lock.json` pins the optional official client independently from the SDK peer suite.

The [Rattle client checks](client.md) also run under `--example`. Run `python3 tools/client.py` to isolate the paired process tests. The oracle checks attempt numbers and cleanup markers independently of client assertions.

For changes to either driver or the peer harness, also run the [TypeScript client and server suite](peer.md). Its locked npm project lives in `tools/peer`. The ordinary proof runner never installs npm packages. The API generator checks `build/peer.json` independently against the source, peer package, lockfile and executable before showing a peer pass.

## Container toolchain and trust

The [community image](https://github.com/nwnuyhs/rattle-docker) includes the compiler and packaged standard library from [rattleup](https://github.com/mikamika06/rattleup). The runner requests `linux/amd64` explicitly. In the local [OrbStack](https://docs.orbstack.dev/docker/) experiment on Apple Silicon, the emulated CPU did not advertise AVX2 through CPUID but a direct vector calculation and the actual proved build both succeeded. Test the workload on each machine. If unsupported instructions, timeouts or memory errors occur, investigate the engine and use native Linux as the comparison.

The [reported bootstrap hashes](https://github.com/anthropics/rattle/issues/13) provide a cross-check for the compiler. The image, wrapper, cached proofs, translation and build host are still trusted inputs. Each container uses a read-only root, a temporary work area, no network after the image pull, a non-root user, four CPU equivalents and a 6 GiB limit. The runner leaves the source tree untouched. The verifier snapshots a fixed list of files, rejects symlinks and streams the compiler inputs and, for the positive run, a synthetic fixture corpus to a temporary container filesystem via standard input. Container UID 1000 needs no access to the host checkout. Each SDK build has 225 seconds (allowing extra time for Linux amd64 emulation), the compiler smoke test has 180 seconds, the example has 15 seconds, each of the two test probes has 30 seconds, each standalone server case has 5 seconds, paired clients and servers have 8 and 10 seconds respectively before shutdown escalation and the outer Docker command has 300 seconds including any pull.

Use `python3 tools/verify.py --example` for one checked build with executable assertions. The full command starts a separate container for each mutation. It clears previous evidence before starting, checks that inputs stayed fixed and publishes the report by atomic rename. The report is a local record, not a signed attestation.

## Native build path

Bazel remains the source-build baseline. [MODULE.bazel](../MODULE.bazel) and [BUILD.bazel](../BUILD.bazel) follow [upstream's external module example](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/outside). After bootstrapping the pinned upstream checkout, set `RATTLE_DIR` to its absolute `rattle/` subdirectory containing `MODULE.bazel`. The following native targets await an independent Linux run.

```sh
bazel build --override_module="rattle=$RATTLE_DIR" //:prism_mcp_rattle
bazel run --override_module="rattle=$RATTLE_DIR" //:stock_example
```

The checked container path builds the example crate directly with the prebuilt toolchain. The proof imports refer to the crate name `prism_mcp_rattle`. The Bazel example target uses that prefix and exposes `stock_example` as an alias. It does not exercise these Bazel targets. See [operations](operations.md) for bootstrap requirements.

## Source documentation standard

Use `//!` for module scope and `///` for every exported item. Write a one-sentence summary and the following sections for functions in order. Document every public symbol before merging it. Use native `requires` and `ensures` for machine-checkable conditions where applicable. Explain the assumptions in prose too.

| Section | Include |
| --- | --- |
| Arguments | Ownership, units, trusted sources and bounds |
| Returns | What success means, including effects |
| Errors | Failure semantics, retry safety and whether a handler could have run |
| MCP | Dated specification revision and method, or a reason the helper is generic |
| Verification | Rule ID, exact scope, exclusions and evidence location |
| Example | Short runnable example included in the checked demonstration |

[The generator](../tools/api_docs.py) covers the interactions, primitives, schema, testing, client, server and catalog types, public fields, variants, methods and registration function alongside both stock exports. It renders opaque types without private fields, includes the client tutorial and tests, server example and full catalog tutorial and retains the multi-line contract of `decide_stock`. Its restricted parser checks the known export inventory and requires each documented call in the executable example. A missing or stale report leaves the page without a checked status. Expand it with parser tests for additional declarations before adding exports. The longer-term plan is a syntax-aware inventory, separate reference pages, checked examples and per-symbol evidence across versions. Preserve HTML escaping and keep proof status outside editable comments.

## Distribution

For packaging changes, run `python3 tools/test_preview.py` and follow the [preview build and verification steps](preview.md). Add new public inputs explicitly to the source inventory. The packaged launcher uses only the Python standard library and Docker. Keep Bazel pins and reproducible commands available without a registry account. Evaluate [Open Rattle documentation](https://github.com/openrattleorg/rattle/tree/main/stack/docs), [cargo-rattle](https://github.com/openrattleorg/rattle/tree/main/stack/cargo-rattle) and its [community index](https://github.com/openrattleorg/crates-index) as optional integrations. Before adopting a package path, prove that native `.rt` files and proof inputs survive packaging, dependency resolution and clean consumer builds. A separate documentation product can wait until a second project benefits from the tool.
