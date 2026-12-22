"""Build the synthetic stock server in Docker and relay stdin without a host mount."""
import argparse
import os
import select
import subprocess
import sys

import verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", action="store_true", help="two synthetic tools and handler markers on stderr")
    mode = "--stdio-peer" if parser.parse_args().peer else "--stdio"
    archive = verify.archive(verify.snapshot())
    # Consume exactly the tar bytes before passing the same pipe to the server.
    # Compiler output and image diagnostics must never share protocol stdout.
    build = verify.COMPILE.replace("tar -xf -", f"head -c {len(archive)} | tar -xf -")
    script = "set -o pipefail\n{\n" + verify.CHECK + build + "} >&2\nexec /tmp/example " + mode
    with subprocess.Popen(verify.docker_command(script, True), stdin=subprocess.PIPE) as process:
        try:
            process.stdin.write(archive)
            process.stdin.flush()
            while process.poll() is None:
                if not select.select([sys.stdin], [], [], 0.25)[0]:
                    continue
                chunk = os.read(0, 4096)
                if not chunk:
                    break
                process.stdin.write(chunk)
                process.stdin.flush()
        except BrokenPipeError:
            pass
        finally:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
        status = process.wait()
        if mode == "--stdio-peer" and status == 0:
            print("peer server exited cleanly", file=sys.stderr)
        return status


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
