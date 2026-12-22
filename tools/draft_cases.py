"""Offline test vectors derived from the official JSON Schema validation suite."""
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import subprocess
import sys

REVISION = "5010d028b8ad1ae1cce4ee85e495730cd38f374a"
FIXTURE = "tests/draft2020-12.jsonl"
LICENSE = "tests/JSON-Schema-Test-Suite-LICENSE"
ROOT = Path(__file__).resolve().parents[1]


def applies(spec):
    if not spec:
        return True
    for term in spec.split(","):
        release = int(term.lstrip("<="))
        if term.startswith("<="):
            valid = 2020 <= release
        elif term.startswith("="):
            valid = 2020 == release
        else:
            valid = 2020 >= release
        if 2020 <= release:
            break
    return valid


def encode(value):
    # Preserve arbitrary precision numeric instances without a binary float round trip.
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(map(encode, value)) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(encode(k) + ":" + encode(v) for k, v in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)


def generate(repo):
    head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
    if head != REVISION:
        raise ValueError(f"Check out {REVISION} first")
    rows = []
    skipped = {}
    root = repo / "validation/tests"
    optional = ("bignum", "dynamicRef", "ecmascript-regex", "float-overflow", "non-bmp-regex")
    paths = sorted(root.glob("*.json")) + [root / "optional" / (name + ".json") for name in optional]
    for path in paths:
        label = path.relative_to(root).with_suffix("").as_posix()
        for i, group in enumerate(json.loads(path.read_bytes(), parse_float=Decimal)["tests"]):
            if not applies(group.get("compatibility")):
                continue
            reason = None
            if "format-assertion" in group.get("tags", []):
                reason = "optional format assertion"
            if path.stem == "vocabulary":
                reason = "custom dialect"
            if reason:
                skipped[reason] = skipped.get(reason, 0) + len(group["tests"])
                continue
            for j, test in enumerate(group["tests"]):
                rows.append(encode([f"{label}/{i}/{j}", test["valid"], group["schema"],
                                    test["data"], group.get("externalSchemas", {})]) + "\n")
    print("Excluded", skipped)
    return "".join(rows).encode()


def payload(raw):
    if hashlib.sha256(raw).hexdigest() != "107c7f202f2fe7a49f61d1c5b6fc52f1c3ed7b52eb58180fd0bbf1da986e8ef1":
        raise ValueError("Draft fixture differs from reviewed revision")
    lines, labels = [], []
    for row in raw.split(b"\n")[:-1]:
        name, valid, schema, value, resources = json.loads(row, parse_float=Decimal)
        labels.append((name, valid))
        lines.append(encode(schema) + "\t" + encode(value) + "\t" + encode(resources) + "\n")
    return "".join(lines).encode(), labels


def check(raw, observations):
    _, labels = payload(raw)
    actual = observations.splitlines()
    if len(actual) != len(labels):
        raise ValueError(f"Expected {len(labels)} draft verdicts, received {len(actual)}")
    failures = [name for (name, valid), line in zip(labels, actual) if line != str(valid).lower()]
    if failures:
        raise ValueError(f"{len(failures)} draft mismatches including {failures[:10]}")
    return len(labels)


if __name__ == "__main__":
    repo = Path(sys.argv[1])
    raw = generate(repo)
    print(raw.count(b"\n"), hashlib.sha256(raw).hexdigest())
    (ROOT / FIXTURE).parent.mkdir(exist_ok=True)
    (ROOT / FIXTURE).write_bytes(raw)
    (ROOT / LICENSE).write_bytes((repo / "LICENSE").read_bytes())
