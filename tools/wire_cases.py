"""Independent synthetic wire cases for the example's test-only stdin probe."""
import json


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def cases(fixtures):
    rows = json.loads(fixtures)
    if len(rows) != 7:
        raise ValueError("Review the stock fixture inventory")
    for row in rows:
        yield compact(row["request"]), "Request"
        yield compact(row["expected"]), "Error" if "error" in row["expected"] else "Result"

    prefix = '{"jsonrpc":"2.0","method":"tools/call"'
    for token in ['"3"', '3', '0', '-0', '9007199254740992', '9007199254740993',
                  '-9223372036854775808', '18446744073709551615', '1.000e+42', '1E-300']:
        yield prefix + ',"id":' + token + '}', "Request"
    yield prefix + '}', "Notification"
    yield prefix + ',"params":{}}', "Notification"
    for tail in ['"id":null', '"id":true', '"id":[]', '"params":null', '"params":[]',
                 '"result":{}', '"error":{}']:
        yield prefix + ',' + tail + '}', "Invalid"
    for line in ['{}', 'null', '{"jsonrpc":"1.0","method":"x"}', '{"jsonrpc":"2.0","method":1}',
                 '{"jsonrpc":"2.0","result":{}}', '{"jsonrpc":"2.0","error":{"code":0}}',
                 '{"jsonrpc":"2.0","id":2,"error":{},"result":{}}',
                 '{"jsonrpc":"2.0","error":{"code":1.5,"message":"x"}}']:
        yield line, "Invalid"
    yield '{"jsonrpc":"2.0","error":{"code":-32700,"message":"invalid"}}', "Error"
    yield '[{"jsonrpc":"2.0","id":1,"method":"x"}]', "Batch"
    yield r'{"\u0073ku":"\uD83E\uDD89\/\\\"\n\t\b\f\r\u0000","value":[true,false,null]}', "Invalid"
    yield ' \t{"猫":"é🐈","a":{"a":0}}  ', "Invalid"
    yield compact({"text": "".join(chr(n) for n in range(32))}), "Invalid"
    yield compact({"key" + str(n): n for n in range(1024)}), "Invalid"
    yield "9" * 256, "Invalid"
    yield "[" * 64 + "0" + "]" * 64, "Batch"
    yield "[" + "0," * 16382 + "0]", "Batch"

    # Invalid lines are protocol-independent parser cases. The third field
    # checks the byte offset at detection, including after multibyte input.
    for line, category, offset in [
        (r'{"sku":"A","\u0073ku":"B"}', "DuplicateKey", 11),
        (r'{"猫":1,"\u732b":2}', "DuplicateKey", 9),
        ('{"x":{"k":1,"k":2}}', "DuplicateKey", 12),
        ('{"x":1,}', "Syntax", 7), ('[1,]', "Syntax", 3),
        ('"a\tb"', "Syntax", 2), (r'"\q"', "Escape", 3),
        (r'"\uD800"', "Escape", 7), (r'"\udc00"', "Escape", 7),
        (r'"\ud800\u1234"', "Escape", 13), (r'"\u00XZ"', "Escape", 5),
        ('false true', "Trailing", 6), ('01', "Trailing", 1),
        ('1.', "Syntax", 2), ('-1e+', "Syntax", 4), ('-', "Syntax", 1),
        ('NaN', "Syntax", 0), ('   ', "Syntax", 3), ('tru', "Syntax", 3),
        ('9' * 257, "NumberLength", 256),
        ('[' * 65 + ']' * 65, "Depth", 64),
        ('[' + '0,' * 16383 + '0]', "Tokens", 32767),
    ]:
        yield line, f"Rejected\t{category}\t{offset}"


def payload(fixtures):
    return "".join(line + "\n" for line, _ in cases(fixtures)).encode("utf-8")


def decoded(text):
    # Use a tagged representation so 1, true, 1.0 and "1" never compare equal.
    def number(token):
        return ("number", token)

    def reject(token):
        raise ValueError("Non-JSON numeric constant")

    return json.loads(text, parse_int=number, parse_float=number, parse_constant=reject,
                      object_pairs_hook=lambda pairs: ("object", pairs))


def check(fixtures, output):
    expected = list(cases(fixtures))
    lines = output.removesuffix("\n").split("\n")
    if len(lines) != len(expected):
        raise ValueError(f"Expected {len(expected)} probe observations, got {len(lines)}")
    for index, ((source, kind), line) in enumerate(zip(expected, lines), 1):
        if kind.startswith("Rejected"):
            matches = line == kind
        else:
            observed, _, encoded = line.partition("\t")
            matches = observed == kind and decoded(source) == decoded(encoded)
        if not matches:
            raise ValueError(f"Probe case {index} expected {kind}, got {line.partition(chr(9))[0]}")
    return len(lines)
