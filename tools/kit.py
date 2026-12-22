"""Create a standalone, source-based Rattle stock app or check this machine."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "starter"
sys.path.insert(0, str(STARTER))
import runner

TEMPLATES = ("dev.py", "runner.py", "definitions.py", "README.md", "lookup.json", "demo.rt",
             "app.rt", "peer.mjs", "package.json", "package-lock.json")
INPUTS = ("tools/kit.py", "tools/test_kit.py", "tools/onboarding.py",
          *("starter/" + name for name in TEMPLATES))


def scaffold(destination):
    files = {"sdk/" + name + ".rt": runner.regular(ROOT / "src" / (name + ".rt")) for name in runner.SDK}
    for path in ("toolchain.json", "proofs/Lib.antt", "LICENSE", "NOTICE.md", "notices/MCP-LICENSE", "notices/UNICODE-LICENSE", ".gitattributes"):
        files[path] = runner.regular(ROOT / path)
    for name in TEMPLATES:
        path = "src/" + name if name.endswith(".rt") else name
        if name == "lookup.json":
            path = "stock.template.json"
        files[path] = runner.regular(STARTER / name)
    files["tools/stock.lookup.json"] = files["stock.template.json"]
    files[".gitignore"] = b"/build/\n/node_modules/\n__pycache__/\n.env*\n"
    # No merge or overwrite, even for an empty directory or dangling symlink.
    destination.mkdir(parents=True)
    for path, body in files.items():
        target = destination / path
        target.parent.mkdir(exist_ok=True)
        with target.open("xb") as file:
            file.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("doctor", help="check the Docker compiler lane")
    modes.add_parser("new", help="create a project in a new directory").add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "doctor":
            runner.doctor(ROOT)
        else:
            scaffold(args.directory)
            print(f"Created {args.directory}. Inside it run python3 dev.py test")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Developer kit failed. {error}")
