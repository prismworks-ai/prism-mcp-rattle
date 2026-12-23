"""Independent expected decisions for the synthetic P1.3 probe."""
import json
from typing import NamedTuple

from wire_cases import compact, decoded

PREFIX = "io.modelcontextprotocol/"
VERSION = PREFIX + "protocolVersion"
CAPS = PREFIX + "clientCapabilities"
INFO = PREFIX + "clientInfo"
REVISION = "2026-07-28"
META = {VERSION: REVISION, CAPS: {}}
PATH = "/params/_meta"
VERSION_PATH = PATH + "/io.modelcontextprotocol~1protocolVersion"
CAPS_PATH = PATH + "/io.modelcontextprotocol~1clientCapabilities"
MESSAGES = {-32700: "Parse error", -32600: "Invalid request", -32601: "Method not found",
            -32602: "Invalid params", -32022: "Unsupported protocol version."}


class Case(NamedTuple):
    source: str
    rule: str
    path: str = ""
    reply: str = "-"


def request(method="server/discover", token="1", meta=META, **params):
    return '{"jsonrpc":"2.0","id":' + token + ',"method":' + compact(method) + \
        ',"params":' + compact({"_meta": meta, **params}) + '}'


def reject(source, rule, path, code=-32602, token="1", data=None):
    error = {"code": code, "message": MESSAGES[code]}
    if data is not None:
        error["data"] = data
    identity = "" if token is None else '"id":' + token + ','
    return Case(source, rule, path, '{"jsonrpc":"2.0",' + identity + '"error":' + compact(error) + '}')


def pair(source, response, rule, path=""):
    return Case("C\t" + source + "\t" + response, rule, path)


def result(token="1", **fields):
    return '{"jsonrpc":"2.0","id":' + token + ',"result":' + compact(fields) + '}'


def alignment_cases():
    # Opaque JSON admits fractions and explicit nulls inside an object.
    caps = {"extensions": {"com.example/options": {"nested": [None, {"value": 1.25}]}}}
    yield Case(request(meta={**META, CAPS: caps}), "request")
    for value in (None, 1.25, []):
        bad = {"extensions": {"com.example/options": value}}
        yield reject(request(meta={**META, CAPS: bad}), "capabilities", CAPS_PATH)
    for value in ("opaque", -1, 0):
        yield Case(request(meta={**META, "progressToken": value}), "request")
    for code in (False, None, "1", 0.25):
        yield pair(request(), compact({"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": "err"}}),
                   "response_envelope")
    # Walk every concrete CacheableResult, including read and discovery.
    cached = [
        (request(), dict(capabilities={}, supportedVersions=[REVISION])),
        (request("tools/list"), dict(tools=[])),
        (request("resources/list"), dict(resources=[])),
        (request("resources/templates/list"), dict(resourceTemplates=[])),
        (request("prompts/list"), dict(prompts=[])),
        (request("resources/read", uri="stock://a"), dict(contents=[])),
    ]
    for source, fields in cached:
        for ttl in (2.0, -1, 0.25, None, True, 2**64):
            reply = result(resultType="complete", cacheScope="private", ttlMs=ttl, **fields)
            yield pair(source, reply, "complete" if ttl == 2 else "result_shape", "" if ttl == 2 else "/result")
        yield pair(source, result(resultType="future", cacheScope="private", ttlMs=0, **fields),
                   "unknown_result", "/result/resultType")
    call = request("tools/call", name="x")
    complete = request("completion/complete", ref={"type": "ref/prompt", "name": "lookup"},
                       argument={"name": "sku", "value": "A"})
    for n, ok in [(0, True), (2.0, True), (2**53-1, True), (-1, False), (1.1, False),
                  (2**53, False), (None, False), (True, False)]:
        item = {"uri": "stock://a", "name": "demo", "size": n}
        for source, fields in [
            (request("resources/list"), dict(resources=[item], ttlMs=0, cacheScope="private")),
            (call, dict(content=[dict(item, type="resource_link")])),
            (complete, dict(completion={"values": [], "total": n})),
        ]:
            yield pair(source, result(resultType="complete", **fields),
                       "complete" if ok else "result_shape", "" if ok else "/result")
    for source in [complete, request("prompts/get", name="p"),
                   request("subscriptions/listen", notifications={"toolsListChanged": True})]:
        yield pair(source, result(resultType="future"), "unknown_result", "/result/resultType")


def cases(fixtures):
    yield from alignment_cases()
    for row in json.loads(fixtures):
        label = row["label"]
        source = compact(row["request"])
        if label == "unsupported-version":
            yield Case(source, "unsupported_version", VERSION_PATH, compact(row["expected"]))
            continue
        yield Case(source, "request")
        if label in {"valid", "invalid-argument", "hidden", "unknown"}:
            mode = "A" if row["policy"] == "allow" else "D"
            yield Case(mode + "\t" + source, "stock_admitted" if label == "valid" else "stock_denied")
        rule = {"invalid-argument": "tool_error", "hidden": "peer_params",
                "unknown": "peer_params"}.get(label, "complete")
        yield pair(source, compact(row["expected"]), rule)

    yield reject("{", "json", "", -32700, None)
    yield reject("[]", "envelope", "", -32600, None)
    yield reject('{"jsonrpc":"1.0","method":"x","id":"X"}', "envelope", "", -32600, '"X"')
    yield reject('{"jsonrpc":"2.0","method":"x","id":1}', "params", "/params")
    yield reject('{"jsonrpc":"2.0","method":"x","params":{},"id":1}', "metadata", PATH)
    for source in ['{"jsonrpc":"2.0","method":"notifications/cancelled"}',
                   '{"jsonrpc":"2.0","method":"private","params":null}',
                   '{"jsonrpc":"2.0","method":"tools/call"}']:
        yield Case(source, "notification")
    for source in ['{"jsonrpc":"2.0","result":{}}', '{"jsonrpc":"2.0","error":false}']:
        yield Case(source, "peer_response")
    for token in ["null", "true", "[]", "{}"]:
        yield reject(request(token=token), "envelope", "", -32600, None)
    for token in ["1.0", "1e0", "-2.5"]:
        yield reject(request(token=token), "request_id", "/id", -32600, None)
    for token in ['"3"', '3', '0', '-0', '""', '"猫\\n\\""', '9007199254740993', '9' * 256]:
        yield reject(request("secret.method", token), "method", "/method", -32601, token)
    for meta in [None, [], {**META, "bad key": 1}, {**META, "9a/feature": {}},
                 {**META, "com..example/flag": True}, {**META, "a/b/c": 1}]:
        yield reject(request(meta=meta), "metadata", PATH)
    for meta in [{CAPS: {}}, {**META, VERSION: 42}]:
        yield reject(request(meta=meta), "version", VERSION_PATH)
    for version in ["2025-11-25", 'future"\nversion']:
        yield reject(request(meta={VERSION: version}), "unsupported_version", VERSION_PATH, -32022,
                     data={"requested": version, "supported": [REVISION]})
    yield reject(request(meta={VERSION: REVISION}), "capabilities", CAPS_PATH)
    for caps in [None, [], {"roots": True}, {"sampling": {"tools": False}},
                 {"elicitation": {"form": None}}, {"experimental": {"x": 1}},
                 {"extensions": {"unqualified": {}}}]:
        yield reject(request(meta={**META, CAPS: caps}), "capabilities", CAPS_PATH)
    yield Case(request(meta={**META, "com.example/a-1": None, "progressToken": 9007199254740993,
                             CAPS: {"extensions": {"com.example/test": {}}}}), "request")
    for value in [None, {}, {"name": "client", "version": 3}]:
        yield reject(request(meta={**META, INFO: value}), "client_info", PATH + "/io.modelcontextprotocol~1clientInfo")
    for value in [None, [], 1.5]:
        yield reject(request(meta={**META, "progressToken": value}), "progress_token", PATH + "/progressToken")
    for method, field in [("tools/list", "tools"), ("resources/list", "resources"),
                          ("resources/templates/list", "resourceTemplates"), ("prompts/list", "prompts")]:
        page = dict(resultType="complete", cacheScope="private", ttlMs=500, **{field: []})
        yield pair(request(method, cursor=""), result(**page, nextCursor="opaque"), "complete")
        yield pair(request(method), result(**page, nextCursor=1), "result_shape", "/result")
        yield reject(request(method, filter="extra"), "list_params", "/params")
        yield reject(request(method, requestState="retry"), "list_params", "/params")
    yield reject(request("tools/list", cursor=None), "cursor", "/params/cursor")
    yield reject(request("tools/call"), "tool_name", "/params/name")
    yield reject(request("tools/call", name="x", arguments=[]), "arguments", "/params/arguments")
    yield Case(request("tools/call", name="x", requestState="opaque"), "request")
    yield reject(request("tools/call", name="x", inputResponses="private"), "continuation_params", "/params")
    listen = request("subscriptions/listen", notifications={"toolsListChanged": True})
    yield Case(listen, "request")
    yield reject(request("subscriptions/listen", notifications={"toolsListChanged": 1}),
                 "subscription_filter", "/params/notifications")
    for identity in (1, "1"):
        closed = result(resultType="complete", _meta={"io.modelcontextprotocol/subscriptionId": identity})
        yield pair(listen, closed, "complete" if identity == 1 else "result_shape", "" if identity == 1 else "/result")
    for args in [{"sku": "A18"}, {"sku": "A17", "x": 1}, {}, {"sku": None}]:
        yield Case("A\t" + request("tools/call", name="stock.lookup", arguments=args), "stock_denied")
    raw = request("tools/call", name="stock.lookup", arguments={"sku": "A17"})
    yield reject("A\t" + raw.replace('"sku":', r'"sku":"A17","\u0073ku":'), "json", "", -32700, None)
    yield reject("A\t" + raw.replace(REVISION, "old"), "unsupported_version", VERSION_PATH, -32022,
                 data={"requested": "old", "supported": [REVISION]})

    call = request("tools/call", name="stock.lookup")
    complete = {"resultType": "complete", "content": []}
    yield pair(call, "not JSON", "response_json")
    yield pair(call, '{"jsonrpc":"2.0","id":1,"result":{},"error":{}}', "response_envelope")
    yield pair(call, result('"1"', **complete), "correlation", "/id")
    yield pair(call, result("1.2", **complete), "response_id", "/id")
    for token, returned, ok in [("-0", "0", True), ('"\\u0061"', '"a"', True),
                               ("9007199254740992", "9007199254740993", False)]:
        yield pair(request("tools/call", token, name="x"), result(returned, **complete),
                   "complete" if ok else "correlation", "" if ok else "/id")
    for fields in [{}, {"resultType": None}]:
        yield pair(call, result(**fields), "result_type", "/result/resultType")
    yield pair(call, result(resultType="secret"), "unknown_result", "/result/resultType")
    yield pair(call, result(**complete, isError=1), "tool_error_flag", "/result/isError")
    yield pair(call, result(**complete, _meta={PREFIX + "serverInfo": {}}), "result_metadata", "/result/_meta")
    yield pair(call, result(**complete, structuredContent=None), "complete")
    for method in ["tools/list", "server/discover"]:
        yield pair(request(method), result(**complete), "result_shape", "/result")
        yield pair(request(method), result(resultType="input_required", requestState="opaque"),
                   "input_not_allowed", "/result/resultType")
    yield pair(call, result(resultType="input_required", requestState="opaque"), "input_required")
    yield pair(call, result(resultType="input_required", requestState=None), "request_state", "/result/requestState")
    for fields in [{}, {"inputRequests": {}}, {"inputRequests": {"key": {"method": "roots/list"}}}]:
        yield pair(call, result(resultType="input_required", **fields), "input_requests", "/result/inputRequests")
    prompt = {"method": "elicitation/create", "params": {"message": "synthetic", "requestedSchema": {"type": "object", "properties": {}}}}
    need = result(resultType="input_required", inputRequests={"a": prompt})
    for caps, permitted in [({"elicitation": {}}, True), ({}, False), ({"elicitation": {"url": {}}}, False)]:
        source = request("tools/call", meta={**META, CAPS: caps}, name="x")
        yield pair(source, need, "input_required" if permitted else "input_requests",
                   "" if permitted else "/result/inputRequests")

    url = {"method": "elicitation/create", "params": {"mode": "url", "message": "synthetic",
                                                        "url": "https://example.invalid/"}}
    url_need = result(resultType="input_required", inputRequests={"a": url})
    yield pair(request("tools/call", meta={**META, CAPS: {"elicitation": {"url": {}}}}, name="x"),
               url_need, "input_required")
    yield pair(request("tools/call", meta={**META, CAPS: {"elicitation": {}}}, name="x"),
               url_need, "input_requests", "/result/inputRequests")
    bad = {"method": "elicitation/create", "params": {"message": "private", "requestedSchema": {}}}
    yield pair(request("tools/call", meta={**META, CAPS: {"elicitation": {}}}, name="x"),
               result(resultType="input_required", inputRequests={"a": prompt, "b": bad}),
               "input_requests", "/result/inputRequests")
    yield pair(call, result(resultType="complete", content=[{}]), "result_shape", "/result")
    yield pair(request("tools/list"), result(resultType="complete", ttlMs=0, cacheScope="private",
                                             tools=[{"name": "x"}]), "result_shape", "/result")

    for code, rule, data in [
        (-32700, "peer_parse", None), (-32600, "peer_request", None), (-32601, "peer_method", None),
        (-32602, "peer_params", {}), (-32603, "peer_internal", None), (-32020, "peer_header", None),
        (-32021, "peer_capability", {"requiredCapabilities": {"elicitation": {}}}),
        (-32022, "peer_version", {"requested": REVISION, "supported": ["future"]}),
        (-32021, "error_data", {}), (-32022, "error_data", {"requested": "wrong", "supported": []}),
        (1234, "peer_other", None),
    ]:
        reply = {"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": "private", "data": data}}
        yield pair(call, compact(reply), rule, "/error/data" if rule == "error_data" else "")
    yield pair(call, '{"jsonrpc":"2.0","error":{"code":-32700,"message":"unknown"}}', "response_id", "/id")


def payload(fixtures):
    return "".join(case.source + "\n" for case in cases(fixtures)).encode()


def message(text):
    """Compare object semantics while retaining exact number tokens and array order."""
    def normalize(value):
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, tuple) and value[0] == "object":
            fields = {}
            for key, item in value[1]:
                if key in fields:
                    raise ValueError("Duplicate reply field")
                fields[key] = normalize(item)
            return fields
        return value

    return normalize(decoded(text))


def check(fixtures, output):
    expected = list(cases(fixtures))
    lines = output.removesuffix("\n").split("\n")
    if len(lines) != len(expected):
        raise ValueError(f"Expected {len(expected)} protocol observations, got {len(lines)}")
    for i, (case, line) in enumerate(zip(expected, lines), 1):
        fields = line.split("\t", 3)
        if len(fields) != 4 or fields[:3] != [f"op-{i}", case.rule, case.path]:
            raise ValueError(f"Protocol case {i} expected {case.rule} at {case.path!r}")
        reply = fields[3]
        if case.reply == "-":
            if reply != "-":
                raise ValueError(f"Unexpected reply in protocol case {i}")
        elif reply == "-" or message(reply) != message(case.reply):
            raise ValueError(f"Error response mismatch in protocol case {i}")
    return len(lines)
