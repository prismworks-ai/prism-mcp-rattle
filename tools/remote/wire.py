"""Strict single-message framing and the 2026-07-28 HTTP metadata contract."""
import base64
import binascii
import json
import re
from decimal import Decimal, InvalidOperation

REVISION = "2026-07-28"
VERSION = "io.modelcontextprotocol/protocolVersion"
ACCEPT = "application/json, text/event-stream"
LIMIT = 1 << 20
TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
SAFE = (1 << 53) - 1


def require(ok):
    if not ok:
        raise ValueError("Invalid transport data")


def unique(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


def decode(raw):
    require(0 < len(raw) <= LIMIT)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_float=Decimal,
                           parse_constant=lambda _: require(False))
    except (RecursionError, InvalidOperation):
        raise ValueError("Invalid JSON") from None
    require(isinstance(value, dict))
    stack = [(value, 1)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        require(depth <= 65 and count <= 65536)
        if isinstance(item, dict):
            for key, child in item.items():
                key.encode()
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            stack.extend((v, depth + 1) for v in item)
        elif isinstance(item, str):
            item.encode()
    return value


def line(raw):
    # Only for validated JSON. Line breaks outside strings are whitespace.
    # Preserve the exact number tokens for the Rattle admission checks.
    return raw.replace(b"\r", b" ").replace(b"\n", b" ")


def encode(value):
    def render(v):
        if isinstance(v, Decimal):
            require(v.is_finite())
            return str(v)
        if isinstance(v, dict):
            return "{" + ",".join(render(k) + ":" + render(child) for k, child in v.items()) + "}"
        if isinstance(v, list):
            return "[" + ",".join(map(render, v)) + "]"
        return json.dumps(v, ensure_ascii=False, allow_nan=False)
    data = render(value).encode()
    require(len(data) <= LIMIT)
    return data


def sentinel(value):
    return value.startswith("=?base64?") and value.endswith("?=")


def header(value):
    require(isinstance(value, str))
    if value.strip() != value or sentinel(value) or not re.fullmatch(r"[\x20-\x7e]*", value):
        value = "=?base64?" + base64.b64encode(value.encode()).decode() + "?="
    require(len(value) <= 4096)
    return value


def unheader(value):
    require(len(value) <= 4096 and re.fullmatch(r"[\t\x20-\x7e]*", value))
    if sentinel(value):
        try:
            payload = value[9:-2]
            raw = base64.b64decode(payload, validate=True)
            # Strict decoding alone accepts surplus padding on Python 3.11.
            # Require the canonical spelling, including zero unused pad bits.
            require("=?base64?" + base64.b64encode(raw).decode("ascii") + "?=" == value)
            return raw.decode("utf-8")
        except binascii.Error:
            raise ValueError("Invalid encoded header") from None
    return value


def annotations(schema):
    """Compile only static properties paths. Other schema branches cannot supply mirrors."""
    fields = {}

    def visit(node, path):
        if isinstance(node, list):
            for child in node:
                visit(child, None)
        if not isinstance(node, dict):
            return
        if "x-mcp-header" in node:
            key = node["x-mcp-header"]
            require(path and isinstance(key, str) and len(key) <= 128 and TOKEN.fullmatch(key))
            name = "mcp-param-" + key.lower()
            require(name not in fields and len(fields) < 32)
            require(node.get("type") in ("boolean", "string", "integer"))
            fields[name] = (path, node["type"])
        for k, child in node.items():
            if k == "properties" and isinstance(child, dict) and path is not None:
                for prop, sub in child.items():
                    visit(sub, (*path, prop))
            elif k not in ("examples", "const", "enum", "default"):
                visit(child, None)

    require(isinstance(schema, dict) and schema.get("type") == "object")
    visit(schema, ())
    return fields


def mirrors(message, plans, names=None):
    method = message["method"]
    require(isinstance(method, str) and re.fullmatch("[!-~]{1,256}", method))
    params = message.get("params")
    require(isinstance(params, dict) and isinstance(params.get("_meta"), dict))
    version = params["_meta"].get(VERSION)
    require(isinstance(version, str) and re.fullmatch("[!-~]{1,128}", version))
    values = {"mcp-method": method, "mcp-protocol-version": version}
    if method in ("tools/call", "prompts/get", "resources/read"):
        key = "uri" if method == "resources/read" else "name"
        name = params.get(key)
        require(isinstance(name, str))
        values["mcp-name"] = name
    elif names and method in names:
        name = params.get(names[method])
        require(isinstance(name, str))
        values["mcp-name"] = name
    integers = set()
    if method == "tools/call":
        for key, (path, kind) in plans.get(name, {}).items():
            item = params.get("arguments")
            for part in path:
                item = item.get(part) if isinstance(item, dict) else None
            if item is None:
                continue
            if kind == "integer":
                require(type(item) in (int, Decimal) and -SAFE <= item <= SAFE and int(item) == item)
                item = str(int(item))
                integers.add(key)
            elif kind == "boolean":
                require(type(item) is bool)
                item = "true" if item else "false"
            require(isinstance(item, str))
            values[key] = item
    return values, integers


def headers(message, plans, names=None):
    fields, _ = mirrors(message, plans, names)
    result = {k: header(v) if k == "mcp-name" or k.startswith("mcp-param-") else v
              for k, v in fields.items()}
    require(sum(len(k) + len(v) for k, v in result.items()) <= 16384)
    return result


def validate(message, plans, pairs, names=None):
    expected, integers = mirrors(message, plans, names)
    found = unique([(k.lower(), v) for k, v in pairs
                    if k.lower() in ("mcp-name", "mcp-method", "mcp-protocol-version")
                    or k.lower().startswith("mcp-param-")])
    require(found.keys() == expected.keys())
    for k, v in found.items():
        if k.startswith("mcp-param-") or k == "mcp-name":
            v = unheader(v)
        if k in integers:
            require(re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.0+)?", v) and Decimal(v) == Decimal(expected[k]))
        else:
            require(v == expected[k])


def terminal(message, request):
    require(message.get("jsonrpc") == "2.0")
    if "method" in message:
        require("id" not in message and "result" not in message and "error" not in message)
        params = message.get("params")
        require(isinstance(params, dict))
        if request["method"] == "subscriptions/listen":
            meta = params.get("_meta")
            require(isinstance(meta, dict) and meta.get("io.modelcontextprotocol/subscriptionId") == request["id"]
                    and type(meta.get("io.modelcontextprotocol/subscriptionId")) is type(request["id"]))
        elif message["method"] == "notifications/message":
            levels = ("debug", "info", "notice", "warning", "error", "critical", "alert", "emergency")
            threshold = request["params"]["_meta"].get("io.modelcontextprotocol/logLevel")
            level = params.get("level")
            require(threshold in levels and level in levels and levels.index(level) >= levels.index(threshold)
                    and "data" in params and ("logger" not in params or isinstance(params["logger"], str)))
        else:
            token = request["params"]["_meta"].get("progressToken")
            require(message["method"] == "notifications/progress" and token is not None
                    and params.get("progressToken") == token and type(params.get("progressToken")) is type(token))
        return False
    require(type(message.get("id")) is type(request["id"]) and message["id"] == request["id"])
    require(("result" in message) != ("error" in message))
    require(isinstance(message.get("result", message.get("error")), dict))
    return True


async def events(content):
    """WHATWG line endings, comments and multiline data. Never yield a truncated event."""
    buf = bytearray()
    data = []
    size = total = count = 0
    cr = False
    async for chunk in content.iter_chunked(16384):
        total += len(chunk)
        require(total <= 4 * LIMIT)
        for byte in chunk:
            if cr and byte == 10:
                cr = False
                continue
            cr = byte == 13
            if byte not in (10, 13):
                buf.append(byte)
                require(len(buf) <= LIMIT + 6)
                continue
            row = bytes(buf)
            buf.clear()
            row.decode()
            if not row and data:
                count += 1
                require(count <= 256)
                yield b"\n".join(data)
                size = 0
                data.clear()
            elif row.partition(b":")[0] == b"data":
                field = row.partition(b":")[2].removeprefix(b" ")
                size += len(field) + bool(data)
                require(size <= LIMIT)
                data.append(field)
    require(not data and not buf)


def local_schema(schema, fields):
    """Consume only compiled HTTP annotations before Rattle compiles the JSON Schema."""
    from copy import deepcopy
    schema = deepcopy(schema)
    for path, _ in fields.values():
        sub = schema
        for key in path:
            sub = sub["properties"][key]
        del sub["x-mcp-header"]
    return schema
