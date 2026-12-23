# Prism MCP Rattle SDK

Copyright 2026 PrismWorks and the Prism MCP Rattle contributors

Prism MCP Rattle is an independent PrismWorks research project. Original project material is licensed under the [Apache License, Version 2.0](LICENSE). The license permits commercial use without a fee. Preserve applicable attribution and license notices and mark modified files when redistributing. Third-party material remains subject to its own terms. This research preview is intended for evaluation with synthetic inputs.

## Protocol reference

The source archive includes the unchanged [Model Context Protocol TypeScript and JSON Schema references](https://github.com/modelcontextprotocol/modelcontextprotocol/tree/2bbace557bbf2cb5d03d6f9b48905415cd7607b0/schema/2026-07-28) for 2026-07-28 at revision `2bbace557bbf2cb5d03d6f9b48905415cd7607b0`. The generated inventory and Rattle wire descriptors derive from the TypeScript input. The optional schema export adapts the JSON Schema input to preserve JSON numbers, nulls and open alternatives and enforce nonnegative counts. Both pinned inputs remain unchanged. The runtime includes the compiled descriptors. Both archives retain the [upstream licensing record](notices/MCP-LICENSE), including the licensing transition and MIT and Apache texts. Model Context Protocol copyright (c) 2024-2025 Model Context Protocol a Series of LF Projects, LLC. The generated outputs select and transform the pinned reference for this SDK.

## Rattle and the executable

The example is built with [Rattle](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56) from Anthropic PBC at revision `3237c1496bb7566637d2bacf51c67d8c984d4e56`. The runtime archive carries `notices/rattle/LICENSE`, `notices/rattle/NOTICE` and the complete `notices/rattle/notices/` tree from the pinned toolchain image. These upstream records include third-party and compiler notices beyond the code linked into this example. They do not assign a license to the original SDK.

The build uses the [community compiler image](https://github.com/nwnuyhs/rattle-docker). The runtime launcher requests a separate [Alpine image](https://hub.docker.com/_/alpine). Neither container image, the compiler nor its proof cache is included in these archives.

## Validation test data

The source archive includes vectors derived from the [JSON Schema Test Suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite/tree/5010d028b8ad1ae1cce4ee85e495730cd38f374a) with the upstream MIT notice in `tests/JSON-Schema-Test-Suite-LICENSE`. The vectors are test inputs only. The pattern matcher includes character ranges generated from Python's Unicode 16.0.0 character database. Both packages and scaffolded apps carry the [Unicode data terms](notices/UNICODE-LICENSE) from [Unicode](https://www.unicode.org/license.txt).

## Development dependencies

The optional loopback HTTP host uses separately installed Python dependencies. The source archive includes `tools/remote/requirements.txt` with pinned versions and artifact hashes. The dependency inventory records its digest. Review these packages and their licenses before redistribution.

The schema project uses TypeScript 7.1.2 for type checking and an alias (`typescript-ast`) for the TypeScript 5.9.3 parser. The peer project also uses the 7.1.2 compiler. Neither compiler is bundled in the runtime.

The four npm lockfiles identify the generator, starter client, optional official TypeScript client and server dependencies and the optional MCP conformance suite. Their package sources are installed separately. See `evidence/dependencies.json` in each archive for the resolved versions, integrity metadata, reported package licenses and image pins. The optional static fixture check separately requests `jsonschema==4.25.1`. Review notices again before bundling additional dependencies or images.
