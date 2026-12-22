"""Build a fixed source inventory and run only inside ephemeral Linux containers."""
import hashlib
import io
import json
import os
import platform
import re
import select
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import NamedTemporaryFile

SDK = ("extensions", "deprecated", "catalog", "client", "client_io", "envelope", "framing", "json", "lib", "metadata",
       "interactions", "rounds", "streams", "paging", "cache", "primitives", "primitive_wire", "primitive_service", "template", "protocol", "replies", "response", "decimal", "pattern", "unicode_classes", "schema_uri", "schema_rules", "schema_eval", "schema", "server", "stdio", "stock", "testing", "wire")
CHECK = """
test "$(cat /opt/rattle/UPSTREAM_COMMIT)" = "$UPSTREAM"
echo "$COMPILER  /opt/rattle/bin/rattle" | sha256sum -c -
"""
COMPILE = CHECK + """
mkdir /tmp/work
tar xf - -C /tmp/work
timeout -k 5s 180s rattle-run --threads 2 --proved --name prism_mcp_rattle --build-only -o /tmp/app /tmp/work
"""
MAIN = b"""
mod app;
mod definitions;
mod demo;

fn main() {
    if demo::run().is_err() { std::process::exit(1); }
}
"""


def regular(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected regular file {path.name}")
    return path.read_bytes()


def pin(root):
    data = json.loads(regular(root / "toolchain.json"))
    if (data.get("platform") != "linux/amd64"
            or not re.fullmatch(r"ghcr.io/nwnuyhs/rattle@sha256:[a-f0-9]{64}", data.get("image", ""))
            or not re.fullmatch("[a-f0-9]{40}", data.get("upstream", ""))
            or not re.fullmatch("[a-f0-9]{64}", data.get("compiler_sha256", ""))):
        raise ValueError("Invalid toolchain pin. Restore toolchain.json.")
    return data


def docker(config, script):
    return ["docker", "run", "--rm", "-i", "--platform", config["platform"], "--network", "none",
            "--cap-drop", "ALL", "--security-opt=no-new-privileges", "--read-only", "--user", "1000:1000",
            "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=1024m", "--memory=6g", "--cpus=4",
            "--pids-limit=256", "-e", "HOME=/tmp", "-e", "UPSTREAM=" + config["upstream"],
            "-e", "COMPILER=" + config["compiler_sha256"], config["image"], "bash", "-ec", script]


def doctor(root):
    config = pin(root)
    print(f"Host {platform.system()} {platform.machine()}, Python {platform.python_version()}, "
          f"{shutil.disk_usage(root).free / 2**30:.1f} GiB free on project volume")
    print("Build linux/amd64, --proved, 2 threads, isolated, 4 CPUs, 6 GiB limit")
    print("Image", config["image"])
    print("Upstream", config["upstream"])
    print("Compiler SHA-256", config["compiler_sha256"], flush=True)
    if sys.version_info < (3, 10):
        raise ValueError("Install Python 3.10+ and retry.")
    if not shutil.which("docker"):
        raise ValueError("Install Docker CLI and start a local Linux engine. On Windows run inside WSL 2.")
    info = subprocess.run(["docker", "info", "--format", "{{.OSType}} {{.Architecture}} {{.NCPU}} {{.MemTotal}}"],
                          capture_output=True, text=True, timeout=20)
    if info.returncode:
        raise ValueError("Docker unreachable. Start the engine and check docker context ls.")
    system, arch, cpus, memory = info.stdout.split()
    print(f"Docker {system}/{arch}, {cpus} CPUs, {int(memory)/2**30:.1f} GiB memory", flush=True)
    if system != "linux" or int(cpus) < 4:
        raise ValueError("Use a Linux engine with at least four CPUs for this profile.")
    if int(memory) < 6 * 2**30:
        print("Warning: Docker memory is below the 6 GiB build limit.")
    script = CHECK + """
uname -sm
if grep -qw avx2 /proc/cpuinfo; then echo 'AVX2 advertised'
else echo 'AVX2 flag absent. Translation may work. Verify the full build with dev.py test.'; fi
df -h /tmp
timeout -k 5s 180s rattle-run --threads 2 --proved /opt/rattle/examples/hello.rt
"""
    run = subprocess.run(docker(config, script), input=b"", stdout=subprocess.PIPE, timeout=300)
    print(run.stdout.decode(errors="replace").strip())
    if run.returncode or b"hello" not in run.stdout.lower():
        raise ValueError("Pinned compiler smoke test failed. Check image availability, disk, AVX2 and amd64 translation.")
    print("Compiler smoke test passed. Optional SDK peer needs Node.js 22+ and npm.")


def archive(root, generated):
    files = {f"src/{name}.rt": regular(root / "sdk" / (name + ".rt")) for name in SDK}
    files["src/main.rt"] = files.pop("src/lib.rt") + MAIN
    files["src/definitions.rt"] = generated
    for name in ("app", "demo"):
        files[f"src/{name}.rt"] = regular(root / "src" / (name + ".rt"))
    files["proofs/Lib.antt"] = regular(root / "proofs/Lib.antt")
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, body in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(body), 0o444
            tar.addfile(entry, io.BytesIO(body))
    return data.getvalue()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
    Path(file.name).replace(path)


def build(root, config, generated):
    data = archive(root, generated)
    build = root / "build"
    if build.is_symlink():
        raise ValueError("build must be a local directory")
    build.mkdir(exist_ok=True)
    write(build / "definitions.rt", generated)
    script = "{\n" + COMPILE + "} >&2\ncat /tmp/app"
    command = docker(config, script)
    key = sha(json.dumps(command).encode() + data)
    stamp, executable = build / "stamp", build / "app"
    if stamp.is_file() and executable.is_file():
        binary = regular(executable)
        if binary and regular(stamp) == (key + " " + sha(binary)).encode():
            return binary
    print("Building the starter in Docker...", file=sys.stderr)
    run = subprocess.run(command, input=data, stdout=subprocess.PIPE, timeout=300, check=True)
    if not run.stdout.startswith(b"\x7fELF"):
        raise ValueError("Compiler returned an unexpected executable")
    write(executable, run.stdout)
    write(stamp, (key + " " + sha(run.stdout)).encode())
    return run.stdout


def command(config, binary, script):
    # Read exactly the executable, leaving subsequent stdin bytes for the protocol.
    return docker(config, f"""
head -c {len(binary)} > /tmp/app
echo '{sha(binary)}  /tmp/app' | sha256sum -c - >/dev/null
chmod 500 /tmp/app
""" + script)


def serve(config, binary):
    with subprocess.Popen(command(config, binary, "exec /tmp/app --stdio"), stdin=subprocess.PIPE) as child:
        try:
            child.stdin.write(binary)
            child.stdin.flush()
            while child.poll() is None:
                if select.select([sys.stdin], [], [], 0.25)[0]:
                    chunk = os.read(0, 4096)
                    if not chunk:
                        break
                    child.stdin.write(chunk)
                    child.stdin.flush()
            child.stdin.close()
            return child.wait(timeout=35)
        finally:
            if child.poll() is None:
                child.kill()
