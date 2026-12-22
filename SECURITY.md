# Security policy

Prism MCP Rattle is an experimental SDK for local evaluation with synthetic data. No version is supported for production. Maintainers focus on `main` and the newest preview. There is no guaranteed response time or backport window.

## Report privately

Use [Report a vulnerability](https://github.com/prismworks-ai/prism-mcp-rattle/security/advisories/new) in GitHub's Security tab. Please do not disclose suspected vulnerabilities through public issues, discussions, pull requests or CI logs. If the private form is unavailable, open a public issue asking for a private contact channel without including any vulnerability details.

Include the affected revision, platform, transport, configuration, expected behavior, observed impact and a minimal synthetic reproducer. Tell us whether the report affects tool admission, caller isolation, task ownership, input consent, resource limits or the build chain. Omit secrets, private logs, live endpoints and sensitive customer data. Test only in systems you control.

Maintainers will triage privately, check affected revisions, coordinate fixes and agree on disclosure timing with the reporter where possible. If a third-party component is affected, coordinate with its maintainers before disclosing details.

## Evaluation boundary

Keep the example on loopback. Do not connect real tools, credentials or sensitive data. The [checked stock decision](docs/verification.md) covers a single decoded example. The [stability review](docs/stability.md) lists open protocol and toolchain risks. Verify download hashes and inspect the source before running an unsigned preview.
