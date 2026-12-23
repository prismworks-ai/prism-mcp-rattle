# Run the checked example with Docker

Choose **[macOS](#macos), [Linux](#linux) or [Windows](#windows)** to check a Rattle contract and generate a local API page. This research prototype uses synthetic inputs. After setup, [scaffold a local project](developer-experience.md#build-a-local-app) with `python3 tools/kit.py new build/stock-demo` or [run the stock server](server.md) with `python3 tools/serve.py`.

Using the [prebuilt review package](preview.md)? Follow its verification and extraction steps and run `python3 -I launch.py --demo` inside the extracted runtime directory. The steps below cover a source checkout. The [compatibility checks](compatibility.md) list their own optional dependencies.

Already have Python and a running Docker engine? [Check your setup](#check-your-setup).

For [Streamable HTTP](remote.md), use Python 3.11+ in a separate virtual environment. The optional host pairs the source and extracted runtime on macOS, Linux or WSL 2.

## Before you begin

- Open a checkout or extracted source archive in the directory containing `toolchain.json`, `tools/`, `src/` and `proofs/`.
- Use **Python 3.10+** and the Docker CLI with a **local engine running Linux containers**. The quickstart scripts use only the Python standard library. Docker supplies the Rattle toolchain. The optional [TypeScript peer suite](peer.md) and [schema generator](schema/README.md) use Node.js 22+ and npm.
- Allow access to `ghcr.io` for the first pull. The [pinned community image](../toolchain.json) occupies about 4 GB unpacked. Allow extra space for temporary files. The runner requests **4 CPUs** and a **6 GiB memory limit** per container, one at a time.
- The [compiler](https://github.com/anthropics/rattle/blob/main/rattle/README.md) targets **Linux x86-64 with AVX2**. The runner requests `linux/amd64` automatically. ARM machines need compatible translation.

**Tested locally on Apple Silicon with OrbStack.** The Docker Desktop, native Linux and Windows paths follow vendor guidance and still need end-to-end testing.

## macOS

1. Start [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/) or your existing Docker engine. Choose the installer for your chip. We use [OrbStack](https://docs.orbstack.dev/docker/) locally. You only need one engine.
2. Open Terminal. If `python3` is missing or older than 3.10, install a current [Python 3 release for macOS](https://www.python.org/downloads/macos/) and reopen Terminal.
3. Open the repository root in Terminal and [check your setup](#check-your-setup). On Apple Silicon, an ARM Docker server is expected. Leave the architecture selection to the runner.

## Linux

1. Install [Docker Engine for your distribution](https://docs.docker.com/engine/install/) and start the service. Use a regular account with permission to access the local engine. Follow [Docker's Linux post-installation guidance](https://docs.docker.com/engine/install/linux-postinstall/) for access problems. Membership in the `docker` group grants root-level privileges.
2. Install Python 3.10+ through your distribution if necessary. On a current Ubuntu release, see [Ubuntu's Python setup guide](https://ubuntu.com/developers/docs/howto/python-setup/).
3. Open a terminal in the repository root and [check your setup](#check-your-setup).

## Windows

Use **Docker Desktop with its WSL 2 engine**, a Linux distribution such as Ubuntu, and a terminal inside that distribution. Use PowerShell only for the Windows setup steps.

1. Run `wsl --list --verbose` in PowerShell. If your distribution shows version `2`, skip to step 2. For a fresh [WSL installation](https://learn.microsoft.com/en-us/windows/wsl/install), run the following in PowerShell as administrator. Restart if prompted and create your Linux user in Ubuntu. For WSL 1, follow [Microsoft's conversion instructions](https://learn.microsoft.com/en-us/windows/wsl/basic-commands#set-wsl-version-to-1-or-2).

   ```powershell
   wsl --install
   ```

2. Install or start [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/). Select **Linux containers** and the **WSL 2 based engine**. Under **Settings → Resources → WSL Integration**, enable your distribution and apply the change. See [Docker’s WSL integration guide](https://docs.docker.com/desktop/features/wsl/). You do not need a second Docker daemon inside Ubuntu.
3. Open **Ubuntu** from the Start menu or Windows Terminal. Install Python 3.10+ **inside Ubuntu** if needed. A Windows Python installation is separate.
4. Put the checkout in your [Linux home directory](https://docs.docker.com/desktop/features/wsl/best-practices/), for example under `~/projects/`. Use that Linux terminal for every command below.

## Check your setup

Run `python3 tools/kit.py doctor` from the source root for a detailed diagnostic. It reports the host, container architecture, disk space, CPU and memory settings, AVX2 indication and pinned compiler smoke test. The generated app supports `python3 dev.py doctor` with the same checks. Run the full verifier, peer suite and onboarding rehearsal one at a time, especially under CPU translation. Competing builds can exceed the compiler timeout.

Run these commands in the same terminal you will use for the build.

```sh
python3 --version
docker context show
docker version
ls toolchain.json tools/verify.py
```

Check for Python 3.10+, the intended local Docker context, **Client** and **Server** sections with a Linux server, and both filenames. The server may say `linux/arm64` on Apple Silicon. The verifier streams the example source, proof files and synthetic test cases to Docker. No host directory sharing or matching user ID is needed.

Run the compiler smoke test. The first run pulls the image automatically and can take a few minutes.

```sh
python3 tools/verify.py --doctor
```

Expect these lines after any download messages.

```text
/opt/rattle/bin/rattle: OK
Linux x86_64
hello
```

This checks the compiler digest, builds a bundled program with proofs enabled and runs it. If that fails, [troubleshoot the environment](#troubleshooting) before continuing.

## Verify the stock example

```sh
python3 tools/verify.py
```

Look for `interactions: ok`, `pagination: ok`, `primitives: ok`, `client: ok`, `catalog: ok`, `stock-handler-entry`, `server: ok`, `wire: ok`, `framing: ok`, `stock: ok`, `Draft 2020-12: 1518 validation cases passed`, `JSON probe: 72 cases passed` and `Protocol probe: 220 cases passed`. The process tests print `Stdio server: 22 cases passed and truncated EOF rejected` and `Rattle client: 6 supervised scenarios passed`. Expect `Catalog: compiler rejected permit reuse` followed by **17** lines beginning with `Rejected mutation`. These rejections are expected. The verifier changes one rule at a time in a temporary copy and checks that the proof fails for the intended reason. Success ends with the following line.

```text
Recorded V1 evidence for the decoded stock decision in build/evidence.json.
```

The [verification notes](verification.md) explain exactly which properties of the decoded stock decision are checked. The [synchronous operation examples](primitives.md) check both Rattle roles over stdio. The [Draft 2020-12 checks](json-schema.md) run offline against pinned test vectors. The JSON probe exercises the wire path with synthetic messages. The [protocol probe](protocol.md#implemented-wire-checks) checks request decisions, error responses and client interpretation. The [catalog tutorial](catalog.md) invokes a synthetic handler locally. The compiler check attempts to use its permit twice. Neither the catalog nor the wire probes have a proof contract.

During development, run `python3 tools/verify.py --example` to check the contracts and examples in a single container. This skips all mutation tests and leaves the report untouched. Run the full command before sharing results.

## Run the server

Use `python3 tools/serve.py` in the same shell. It builds the isolated stock example and accepts one JSON object per line. [Send a call and inspect the result](server.md). Close stdin to drain work and stop. Use synthetic data only.

## View the result

```sh
python3 tools/api_docs.py
```

Open `build/api/index.html` in a browser. On Windows, run `explorer.exe .` from the WSL terminal to open the current folder in File Explorer, then open `build → api → index.html`. The page should show **Interactions · 7 checks · Pagination · 4 list methods and private cache tests · Synchronous primitives · 6 resource, prompt and completion methods · Rattle client · 6 supervised scenarios passed · Stdio server · 22 scenarios passed · Catalog example checked locally · compiler rejected permit reuse · Stock V1 checked locally · 17 mutations rejected · 1518 Draft 2020-12 cases passed**. The associated `build/evidence.json` records the toolchain, input hashes and executable hash.

The optional [TypeScript SDK tests](peer.md) add a separate peer result covering both directions and both connection modes. A missing peer report is expected after the Python-only quickstart. Run the peer test and regenerate the page to include it.

After a source change, rerun verification and then regenerate the page. The HTML is a snapshot. The containers remove themselves on exit. Docker keeps the image for subsequent runs.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `python3` or `docker` is missing | Reopen your terminal after installation. On Windows, check Python and Docker integration in the same WSL distribution. |
| Only the Docker client appears or the daemon is unreachable | Start the engine. Check `docker context ls` and any `DOCKER_HOST` override. On Linux, confirm the current account has engine access. |
| Docker reports a Windows server, or WSL Integration is missing | Switch to Linux containers and the WSL 2 engine. Apply the distribution setting and reopen its terminal. |
| The image pull fails | Check network or proxy access to GitHub Container Registry and available Docker disk space. Keep the pinned digest. |
| `exec format error`, `Illegal instruction` or a crash before `hello` | Verify amd64 execution support in the Docker engine. If the translation layer cannot run this workload, use an AVX2-capable x86-64 Linux machine. |
| Docker times out during the first download | From the project root, run `docker pull --platform linux/amd64 "$(python3 -c 'import json; print(json.load(open("toolchain.json"))["image"])')"`. Retry the doctor once the image is cached. |
| Expected a regular project file | Check for missing files or symbolic links in the checkout. Restore the original files before verifying. |
| CPU limit error, out-of-memory message or exit 137 | Check the engine's available CPUs, memory and other workloads. Exit 137 can also mean another process killed the container. Check [Docker Desktop resources](https://docs.docker.com/desktop/settings-and-maintenance/settings/) where applicable. |
| Schema or generated descriptor mismatch | Check that `docs/schema/pin.json`, `docs/schema/schema.ts` and `src/wire.rt` are from the same revision. See the [generation guide](schema/README.md) before changing a pin. |
| Digest mismatch or an unexpected proof failure | Stop and check that the source, toolchain pin and proof files are from the same revision. Preserve the error for review. Do not skip proof checking. |
| The API page shows missing or stale evidence | Run the full verifier successfully, then rerun the generator and refresh the page. The doctor alone writes no project evidence. |

For a reproducible issue, include your OS, CPU architecture, Python version, Docker engine and architecture, project revision, failing step and the first relevant error. Remove private paths, credentials and host identifiers.

## Next steps

- [Read the API and build tooling guide](tooling.md) for contributor tests, source documentation conventions and the optional native Bazel path.
- [Validate the seven protocol examples](developer-experience.md) separately. This optional check uses an additional Python dependency.
- Run `python3 tools/client.py` for the [Rattle client walkthrough](client.md). Review the [roadmap](implementation-plan.md) for upcoming work.
