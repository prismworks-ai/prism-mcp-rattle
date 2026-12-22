# Your local stock app

This standalone Prism MCP Rattle starter runs a synthetic MCP 2026-07-28 tools server. Use Python 3.10+ and Docker with Linux amd64 support in a terminal on macOS, Linux or Windows under WSL 2. Run commands in this directory. The first run may pull a large pinned compiler image. No global Rattle install is required.

```sh
python3 dev.py doctor
python3 dev.py test
python3 dev.py client
```

The tests run a successful lookup, malformed input and a denial, then independently check the entry markers. Expect one handler entry for the initial tool. The stock demo identity is synthetic. The policy grants exactly `"A17"` and returns seven units for `stock.lookup`.

## Explain a decision

```sh
python3 dev.py explain stock.lookup '{"sku":"A17"}'
python3 dev.py explain stock.lookup '{"sku":17}'
python3 dev.py explain stock.lookup '{"sku":"A17"}' --identity untrusted
```

Expect `would-allow`, a type error at `/arguments/sku` and `denied`. Omit the JSON argument to read it from stdin. The explainer accepts up to 64 KiB of synthetic arguments and checks the named definition with a fixed identity and a pure predicate. It never issues a permit or calls a handler. Results describe this simulation only.

## Add a tool

```sh
python3 dev.py add stock.reserved --sku B42 --units 2
python3 dev.py inspect
python3 dev.py test
python3 dev.py client
```

`tools/*.json` is the source of truth. Edit a definition and run the checks again. Each file supplies one positive key, unique name, policy label, closed input and output schemas, synthetic grant and expected result. The generator creates the registry, handler adapter, examples and review record. `build/definitions.rt` is regenerated on build. Do not edit that file.

- Change `src/app.rt` to edit the shared handler. Its inputs are a context, a validated string SKU and the configured stock count. Return an integer or a tool error. The SDK validates the output. Use `src/demo.rt` to inspect the local policy and calls.
- The templates specialize in stock tools. Use one required string `sku` with optional length bounds and one required integer `units` with optional range bounds. The grant is a 1–128 character ASCII identifier using letters, digits, hyphens or underscores. Counts must be nonnegative safe integers. Unsupported keywords fail before compilation. Use the SDK catalog directly for other shapes.
- `sdk/testing.rt` supplies in-memory assertions against the real server driver. The test runner checks markers emitted at the start of each generated handler. Keep these tests free of external effects.
- `inspect` emits synthetic examples, grants, contract digests and human review obligations. Generated tools have no proof claim. The vendored stock theorem in `sdk/stock.rt` does not establish anything about these handlers or their policy.

## Use stdio

Run `python3 dev.py serve` from an MCP client with this directory as its working directory. Use `python3` as the executable and `["dev.py", "serve"]` as the arguments. Stdout carries protocol messages only. The first compile can take several minutes, so run `test` first. Close stdin to stop.

Optional official TypeScript client check with Node.js 22+ and npm installed in the same shell follows.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm test
```

The Rattle client rejects numeric SKUs locally. The TypeScript client sends the invalid arguments and expects a corrective tool error. Both require the correct result, policy denial and independent entry count.

## Boundaries

Keep the project and its local build cache trusted. The input digest and executable hash detect stale or damaged files. They cannot establish provenance. Remove the generated `build` directory to force a fresh compile. The Docker runner streams selected files without a checkout mount and disables container networking. The optional npm install accesses the registry.

The public SDK remains a research preview. Use only synthetic data and trusted local code. There is no authentication or production policy. The included SDK code uses Apache-2.0. Preserve `LICENSE` and review `NOTICE.md` before redistribution. This project contains a source snapshot and does not track later SDK changes automatically.
