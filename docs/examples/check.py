"""Check the design fixtures against the pinned MCP definitions. No SDK runs here."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE.parent / "schema" / "pin.json").read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned(path, digest):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"Unexpected digest for {path}")
    return data


def check_alignment(original):
    # Only use the reviewed local generator. No user-supplied reference locations.
    tool = HERE.parents[1] / "tools/schema/compare.mjs"
    derived = json.loads(subprocess.check_output(["node", str(tool), "--emit"]))
    Draft202012Validator.check_schema(derived)
    cases = [
        ("JSONValue", None, False, True),
        ("JSONValue", [None, {"nested": [1.25]}], False, True),
        ("JSONValue", 0.125, False, True),
        ("ElicitResult", {"action": "accept", "content": {"n": 0.5}}, False, True),
        ("ElicitResult", {"action": "accept", "content": {"n": None}}, False, False),
        ("StringSchema", {"type": "string", "minLength": -1}, True, False),
        ("Resource", {"name": "a", "uri": "stock://a", "size": -1}, True, False),
        ("RequestId", 1.25, False, False),
        ("ProgressToken", "abc", True, True),
        ("ProgressToken", True, False, False),
        ("ResultType", "future", True, True),
        ("ResultType", None, False, False),
    ]
    for name, value, prior, expected in cases:
        for document, valid in ((original, prior), (derived, expected)):
            validator = Draft202012Validator({"$defs": document["$defs"], "$ref": "#/$defs/" + name})
            require(validator.is_valid(value) == valid, "Unexpected schema behavior for " + name)
    print(f"{len(cases)} independent alignment comparisons passed.")


def main(path, aligned=False):
    pinned(HERE.parent / "schema" / "schema.ts", PIN["typescript"])
    schema = json.loads(pinned(path, PIN["jsonSchema"]))
    if aligned:
        check_alignment(schema)
    cases = json.loads((HERE / "stock.json").read_text(encoding="utf-8"))
    expected = {
        "discover": ("Discover", None),
        "list": ("ListTools", None),
        "valid": ("CallTool", None),
        "invalid-argument": ("CallTool", None),
        "unknown": ("CallTool", -32602),
        "hidden": ("CallTool", -32602),
        "unsupported-version": ("Discover", -32022),
    }
    by_name = {row["label"]: row for row in cases}
    require(len(by_name) == len(cases) and by_name.keys() == expected.keys(), "Case inventory")
    tool, = by_name["list"]["expected"]["result"]["tools"]
    for key in ("inputSchema", "outputSchema"):
        Draft202012Validator.check_schema(tool[key])

    def validate(name, obj):
        Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + name}).validate(obj)

    for label, (kind, error) in expected.items():
        row = by_name[label]
        req, reply = row["request"], row["expected"]
        validate(kind + "Request", req)
        require(type(req["id"]) is type(reply["id"]) and req["id"] == reply["id"], label)
        require(row["handlerEntries"] == int(label == "valid"), label)
        require(row["policy"] == ("deny" if label == "hidden" else "allow"), label)
        version = req["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"]
        require((version == "2026-07-28") == (error != -32022), label)
        if error is not None:
            validate("JSONRPCErrorResponse", reply)
            require("result" not in reply and reply["error"]["code"] == error, label)
            if error == -32022:
                validate("UnsupportedProtocolVersionError", reply)
                require(reply["error"]["data"] == {"requested": version, "supported": ["2026-07-28"]}, label)
            else:
                validate("InvalidParamsError", reply["error"])
        else:
            validate(kind + "ResultResponse", reply)
            require("error" not in reply and reply["result"]["resultType"] == "complete", label)
        if kind == "CallTool":
            require((req["params"]["name"] == tool["name"]) == (label != "unknown"), label)
            ok = Draft202012Validator(tool["inputSchema"]).is_valid(req["params"]["arguments"])
            require(ok == (label != "invalid-argument"), label)
            if error is None:
                require(reply["result"].get("isError", False) == (not ok), label)
                if ok:
                    Draft202012Validator(tool["outputSchema"]).validate(reply["result"]["structuredContent"])
    require(by_name["unknown"]["expected"]["error"] == by_name["hidden"]["expected"]["error"], "Visibility")
    print(f"{len(cases)} example pairs passed static checks. No handler or proof was executed.")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("Usage: python3 check.py [path/to/pinned/schema.json | --aligned]")
    aligned = sys.argv[1:] == ["--aligned"]
    path = HERE.parent / "schema" / "schema.json" if aligned or len(sys.argv) == 1 else Path(sys.argv[1])
    main(path, aligned)
