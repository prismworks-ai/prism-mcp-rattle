# Contributing to Prism MCP Rattle

A good first contribution turns a surprising MCP exchange into a small, reproducible test. You can also improve the setup guide or check whether a documented example works on your platform. Read our [code of conduct](CODE_OF_CONDUCT.md).

## Start with a question

Search [existing issues](https://github.com/prismworks-ai/prism-mcp-rattle/issues). Use a [report form](https://github.com/prismworks-ai/prism-mcp-rattle/issues/new/choose) for a bug, conformance gap, feature or documentation change. Small fixes can go straight to a pull request. Discuss new public APIs, dependencies or changes to proof assumptions first. The [coverage matrix](docs/stability.md) identifies gaps.

If a report could expose a vulnerability, follow [private reporting](SECURITY.md). Use synthetic examples only. Remove credentials, hostnames, file paths, personal data and actual model conversations from reproduction steps.

## Run a first check

Fork the repository. Create a branch from `main` in your fork. Run the following from the source root with Python 3.10+ and a local [Docker engine](docs/setup.md) capable of running Linux amd64. Use WSL 2 on Windows.

```sh
python3 tools/test_tools.py
python3 tools/test_kit.py
python3 tools/test_preview.py
python3 tools/test_stability.py
python3 tools/stability.py
python3 tools/api_docs.py
```

These commands work offline with the Python standard library. Open `build/api/index.html` for the local reference. To compile and test the Rattle example run `python3 tools/verify.py --example`. The [starter tutorial](docs/developer-experience.md) explains how to change a tool.

## Test the change you made

| Change | Evidence to include |
| --- | --- |
| Driver, framing, policy or proof | A positive and negative case. Run `python3 tools/verify.py` for the checked build, permit reuse and mutation controls. State what remains outside the proof. |
| Schema or generator | Follow [the pinned generation procedure](docs/schema/README.md). Keep both upstream inputs intact. Review each new or removed difference in `tools/schema/alignment.mjs` against the dated protocol and add wire tests. Run `npm --prefix tools/schema test`. |
| Public declarations | Add documented examples and migration guidance. Compare against [the reviewed snapshot](docs/api-review.json). Explain new enum cases and any effect on exhaustive matches. |
| Interoperability | Identify revision, roles and transport. Follow [peer testing](docs/peer.md) and [client and server conformance](docs/conformance.md). Separate an unavailable fixture from a wire defect. |
| Optional host | Use the [HTTP](docs/remote.md) or [compatibility](docs/compatibility.md) checks with a matching extracted runtime. Include cancellation, teardown and disabled behavior where relevant. |
| Documentation or packaging | Exercise the changed commands from a clean directory. Update the [source inventory](tools/preview.py) if a new file belongs in the distributable archive. |

See [tooling](docs/tooling.md) for documentation rules. Keep public symbols documented, callbacks bounded, and identity and policy decisions with the host. A test failure caused by tooling or a timeout is never proof evidence. Do not bypass a failing check by deleting a case, refreshing a baseline without review or disabling validation.

## Open a pull request

1. Keep the scope small. Include the problem, expected behavior, tests run and known gaps. Link the relevant issue or dated protocol rule.
2. Check `git diff --check` and inspect the files in your commit. Leave out build output, installed dependencies, credentials and raw traces.
3. Open a pull request against `main`. Maintainers review behavior, documentation, compatibility and test evidence. A passing automated check alone does not establish protocol conformance.
4. Address feedback on the same branch. The project is experimental and may defer features that would broaden a proof claim or introduce unbounded work.

## Contribution terms and commercial use

You retain copyright in your contributions. By intentionally submitting a contribution for inclusion, you confirm that you have the right to submit it under the [Apache License 2.0](LICENSE). We accept contributions under those terms. Identify any third-party source, changes and required notices before inclusion. No separate contributor agreement or paid membership is required.

Anyone may use original SDK code commercially without a license fee under Apache-2.0, whether or not they contribute. Follow the distribution conditions, including preserving required notices, providing the license and marking modified files. Third-party components retain [their own terms](NOTICE.md). No endorsement or trademark permission is implied.
