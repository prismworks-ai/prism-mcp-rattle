"""Generate one closed stock-family adapter, test vector and review record per file."""
import json
import re


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def fields(obj, required, optional=()):
    require(type(obj) is dict, "expected object")
    for key in obj:
        if key not in (*required, *optional):
            raise ValueError(f"unsupported rule {ascii(key)[:80]}")
    for key in required:
        require(key in obj, f"missing {key}")


def bounds(schema, field, kind, low, high, default_min, default_max):
    fields(schema, ("type", "properties", "required", "additionalProperties"))
    require(schema["type"] == "object" and schema["additionalProperties"] is False
            and schema["required"] == [field], f"expected closed object requiring {field}")
    fields(schema["properties"], (field,))
    rule = schema["properties"][field]
    fields(rule, ("type",), (low, high))
    require(rule["type"] == kind, f"{field} must have type {kind}")
    lo, hi = rule.get(low, default_min), rule.get(high, default_max)
    require(type(lo) is int and type(hi) is int and default_min <= lo <= hi <= default_max,
            f"invalid {low}/{high} range")
    return lo, hi


def identifier(value):
    require(type(value) is str and re.fullmatch(r"[a-z][a-z0-9._-]{0,62}", value),
            "expected a lowercase tool or policy identifier (1–63 characters)")
    return value


def validate(tool):
    fields(tool, ("key", "name", "policy", "inputSchema", "outputSchema", "allowedSku", "units"))
    identifier(tool["name"])
    identifier(tool["policy"])
    require(type(tool["key"]) is int and 0 < tool["key"] < 2**53, "invalid positive key")
    lo, hi = bounds(tool["inputSchema"], "sku", "string", "minLength", "maxLength", 1, 128)
    sku = tool["allowedSku"]
    require(type(sku) is str and re.fullmatch(r"[a-zA-Z0-9_-]+", sku) and lo <= len(sku) <= hi,
            "allowedSku must be a synthetic ASCII identifier within the schema bounds")
    lo, hi = bounds(tool["outputSchema"], "units", "integer", "minimum", "maximum", 0, 2**53 - 1)
    require(type(tool["units"]) is int and lo <= tool["units"] <= hi,
            "units must be a nonnegative safe integer within the schema bounds")


def read(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16384,
            "expected a regular definition up to 16 KiB")
    try:
        tool = json.loads(path.read_bytes(), object_pairs_hook=unique)
        validate(tool)
        return tool
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{path.name}: {error}") from error


def load(directory):
    require(directory.is_dir() and not directory.is_symlink(), "expected a tools directory")
    paths = sorted(directory.glob("*.json"))
    require(1 <= len(paths) <= 64, "provide 1–64 tool definitions")
    tools = [read(path) for path in paths]
    for key in ("key", "name"):
        require(len({t[key] for t in tools}) == len(tools), f"duplicate tool {key}")
    return sorted(tools, key=lambda tool: tool["name"])


def add(root, name, sku, units):
    tools = load(root / "tools")
    identifier(name)
    require(len(tools) < 64 and all(t["name"] != name for t in tools), "tool exists or catalog full")
    tool = read(root / "stock.template.json")
    tool.update(name=name, key=max(t["key"] for t in tools) + 1, allowedSku=sku, units=units,
                policy="demo.read")
    validate(tool)
    with (root / "tools" / (name + ".json")).open("x", encoding="utf-8") as file:
        file.write(json.dumps(tool, indent=2) + "\n")


def compact(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def example(tool):
    sku = tool["allowedSku"]
    denied = ("X" if sku[0] != "X" else "Y") + sku[1:]
    return {"arguments": {"sku": sku}, "denied": {"sku": denied}, "output": {"units": tool["units"]}}


def generate(tools):
    # All identifiers and values have been constrained above. Never substitute
    # free-form manifest data, descriptions or code into the Rattle source.
    code = ["""//! Generated adapters. Edit tools/*.json and src/app.rt.
#![dialect(Rust)]
use crate::catalog::{Context, Record, Scalar, Tool};
use crate::demo::Example;
"""]
    entries = []
    for tool in tools:
        validate(tool)
        key, units = tool["key"], tool["units"]
        sample = example(tool)
        code.append(f'''
fn handle_{key}(ctx: &Context, input: &Record) -> Result<Record, ()> {{
    eprintln!("entry {key} {{}}", ctx.attempt);
    let [(_, Scalar::Text(sku))] = input.as_slice() else {{ return Err(()); }};
    let value = crate::app::inventory(ctx, sku, {units})?;
    Ok(vec![("units".to_string(), Scalar::Integer(value))])
}}
''')
        entries.append(f'''    Example {{
        tool: Tool {{ key: {key}, name: "{tool['name']}", policy: "{tool['policy']}",
            input: r#"{compact(tool['inputSchema'])}"#, output: r#"{compact(tool['outputSchema'])}"#,
            handler: handle_{key} }},
        allowed: "{tool['allowedSku']}", units: {units},
        args: r#"{compact(sample['arguments'])}"#, denied: r#"{compact(sample['denied'])}"#,
        output: r#"{compact(sample['output'])}"#,
    }},''')
    return ("".join(code) + "\npub(super) fn examples() -> Vec<Example> {\n    vec![\n" +
            "\n".join(entries) + "\n    ]\n}\n").encode()
