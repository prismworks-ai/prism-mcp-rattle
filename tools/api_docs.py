"""Generate the client, server, catalog and stock API reference from documented Rattle declarations."""
import json
import re
import sys
from html import escape

import peer_checks
from verify import CONTROLS, REPORT, ROOT, SOURCES, report_fields, snapshot

SECTIONS = ("Arguments", "Returns", "Errors", "MCP", "Verification", "Example")
EXPORTS = {"permits_stock": "V1a", "decide_stock": "V1"}
BLOCK = re.compile(
    r"^((?:///.*\n)+)(#\[total\]\npub fn (\w+)(?:<[^>\n]+>)?\([^{}]+?\) -> [^\n]+)\n"
    r"    (ensures \{[^{}]+\})\n\{", re.M
)


def function_docs(name, comments, demo, prefix):
    lines = [line.lstrip()[3:].strip() for line in comments.splitlines()]
    parts = re.split(r"(?m)^# (\w+)\n", "\n".join(lines))
    if tuple(parts[1::2]) != SECTIONS or not all(s.strip() for s in parts[::2]):
        raise ValueError(f"{name} needs a summary followed by {SECTIONS}")
    sections = dict(zip(SECTIONS, (s.strip() for s in parts[2::2])))
    sample = "\n".join("    " + line for line in sections["Example"].splitlines())
    if f"{prefix}{name}(" not in sample or "\n" + sample + "\n" not in demo:
        raise ValueError(f"Include the {name} example verbatim in the executable")
    return parts[0].strip(), sections


def extract(source, demo):
    """Fail on unrecognized exports rather than silently dropping documentation."""
    items = {}
    for block in BLOCK.finditer(source):
        comments, signature, name, contract = block.groups()
        if name in items:
            raise ValueError(f"Duplicate export {name}")
        summary, sections = function_docs(name, comments, demo, "stock::")
        items[name] = (summary, signature, contract, sections)
    if set(items) != set(EXPORTS) or len(items) != len(re.findall(r"(?m)^\s*pub\b", source)):
        raise ValueError("Review stock exports, /// documentation and contracts")
    return items


CATALOG_TYPES = ("Scalar", "Record", "SchemaError", "Error", "Tool", "Context", "Candidate", "Catalog", "Permit")
PRIMITIVE_TYPES = ("Arguments", "Features", "Resource", "Argument", "Prompt", "Body", "Contents",
                   "Content", "Block", "Role", "Message", "Reference", "Operation", "Answer", "Service")
PRIMITIVE_CALLS = {"new": "Service::", "expand": "primitives::", "bindings": "primitives::"}
CLIENT_TYPES = ("Query", "Fetch", "Client", "Contract", "Reply", "Event", "Error")
CLIENT_CALLS = {"with_extensions": "client.", "extension": "client.", "with_deprecated": "client.", "drain_logs": "client.",
                "with_elicitation": "client.", "respond": "client.", "listen": "client.", "subscriptions": "client.",
                "fetch": "client.", "invalidate": "client.", "request": "client.", "compile": "Contract::", "name": "tool.", "schemas": "tool.", "new": "Client::",
                "stdio": "Client::", "call": "client.", "call_json": "client.", "discover": "client.",
                "list": "client.", "take_frame": "client.", "cancel": "client.", "expire": "client.",
                "receive": "client.", "next_event": "client.", "close": "client."}
SERVER_TYPES = ("Server", "Driver", "View")
SERVER_CALLS = {"with_extensions": "driver.", "with_deprecated": "driver.",
                "with_interactions": "driver.", "with_subscriptions": "driver.", "publish": "driver.", "end_subscriptions": "driver.",
                "with_paging": "driver.", "invalidate": "driver.", "with_service": "Driver::", "with_content": "driver.", "new": "Driver::", "receive": "driver.", "step": "driver.", "shutdown": "driver.",
                "serve_stdio": "driver."}
CATALOG_CALLS = {"new": "Context::", "cancelled": "context.", "freeze": "catalog::", "names": "catalog.", "schemas": "catalog.",
                 "prepare": "catalog.", "invoke": "permit."}
DECLARATION = re.compile(
    r"^((?: *///.*\n)+)(?:#\[derive\(.*\)\]\n)? *(pub (struct|enum|type|fn) (\w+))", re.M
)


def type_signature(source, start, kind):
    if kind == "type":
        return source[start:source.index(";", start) + 1]
    lines = source[start:source.index("\n}", start)].splitlines()
    visible = [lines[0]]
    for index, line in enumerate(lines[1:], 1):
        member = line.strip()
        if member.startswith("///") or (kind == "struct" and not member.startswith("pub ")):
            continue
        comment = lines[index - 1].strip()
        if not comment.startswith("///") or not comment[3:].strip():
            raise ValueError(f"Missing documentation for {member}")
        visible.extend([lines[index - 1], line])
    if len(visible) == 1:
        return lines[0].removesuffix(" {") + "  // opaque"
    return "\n".join(visible + ["}"])


def extract_module(source, demo, types, calls):
    items = {}
    for block in DECLARATION.finditer(source):
        comments, _, kind, name = block.groups()
        if name in items:
            raise ValueError(f"Duplicate export {name}")
        start = block.start(2)
        if kind == "fn" and name in calls:
            summary, sections = function_docs(name, comments, demo, calls[name])
            signature = source[start:source.index(" {", start)]
        elif kind != "fn" and name in types:
            summary = " ".join(line.strip()[3:].strip() for line in comments.splitlines())
            signature = type_signature(source, start, kind)
            sections = {}
        else:
            raise ValueError(f"Review module export {name}")
        if not summary.strip():
            raise ValueError(f"Missing documentation for {name}")
        items[name] = (summary, signature, None, sections)
    exports = re.findall(r"(?m)^ *pub (?!\w+:)", source)
    if set(items) != set(types).union(calls) or len(exports) != len(items):
        raise ValueError("Review module exports and /// documentation")
    return items


def extract_catalog(source, demo):
    return extract_module(source, demo, CATALOG_TYPES, CATALOG_CALLS)


def evidence(files):
    stale = "Stale or incomplete proof report"
    try:
        report = json.loads(REPORT.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "No local proof report"
    except (OSError, ValueError):
        return stale
    if not isinstance(report, dict):
        return stale
    digest = report.pop("executable_sha256", None)
    if (not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
            or report != report_fields(files)):
        return stale
    peer = (f" · TypeScript client and server {peer_checks.VERSION} passed both stdio modes"
            if peer_checks.current(files, digest) else " · No matching TypeScript peer report")
    return (f"Optional features · {len(report['optional_checks'])} checks · Interactions · {len(report['interaction_checks'])} checks · Pagination · {len(report['pagination_checks'])} list methods and private cache tests · Synchronous primitives · {len(report['primitive_methods'])} resource, prompt and completion methods · Rattle client · {len(report['client_scenarios'])} supervised scenarios passed · "
            f"Stdio server · {report['stdio_cases']} scenarios passed · Catalog example checked locally · compiler rejected permit reuse · "
            f"Stock V1 checked locally · {len(CONTROLS)} mutations rejected · {report['draft_cases']} Draft 2020-12 cases passed{peer}")


def render(source, demo, status, catalog=None, tutorial=None, server=None, sample=None, client=None, session=None, testing=None,
           schema=None, schema_tests=None, primitives=None, tutorial_ops=None, interactions=None, extensions=None):
    exports = {}
    links = []
    articles = []
    if extensions is not None:
        types = ("Descriptor", "Route", "Registry")
        items = extract_module(extensions, tutorial_ops, types, {"freeze": "Registry::"})
        for name in (*types, "freeze"):
            title = "Registry::freeze" if name == "freeze" else f"extensions::{name}"
            exports["extensions-" + name] = (title, items[name])
    if interactions is not None:
        types = ("Challenge", "Decision", "Step", "Change", "Broadcast")
        items = extract_module(interactions, "", types, {})
        for name in types:
            exports["interactions-" + name] = (f"interactions::{name}", items[name])
    if primitives is not None:
        items = extract_module(primitives, tutorial_ops, PRIMITIVE_TYPES, PRIMITIVE_CALLS)
        for name in (*PRIMITIVE_CALLS, *PRIMITIVE_TYPES):
            owner = "Service" if name == "new" else "primitives"
            exports["primitive-" + name] = (f"{owner}::{name}", items[name])
        articles.append("<details><summary>Interactions, pagination and primitive examples</summary>"
                        f"<pre>{escape(tutorial_ops)}</pre></details>")
    if schema is not None:
        calls = {"compile": "Schema::", "with_resources": "Schema::", "validate_json": "schema."}
        items = extract_module(schema, schema_tests, ("Schema",), calls)
        for name in (*calls, "Schema"):
            title = f"Schema::{name}" if name in calls else "schema::Schema"
            exports["schema-" + name] = (title, items[name])
    if testing is not None:
        items = extract_module(testing, sample, ("Expect",), {"call": "testing::"})
        for name in ("call", "Expect"):
            exports["testing-" + name] = (f"testing::{name}", items[name])
    if client is not None:
        items = extract_module(client, session + "\n" + (tutorial_ops or ""), CLIENT_TYPES, CLIENT_CALLS)
        for name in (*CLIENT_CALLS, *CLIENT_TYPES):
            owner = "Contract" if name in ("compile", "name", "schemas") else "Client"
            title = f"{owner}::{name}" if name in CLIENT_CALLS else f"client::{name}"
            exports["client-" + name] = (title, items[name])
        articles.append("<details><summary>Client tutorial and in-memory tests</summary>"
                        f"<pre>{escape(session)}</pre></details>")
    if server is not None:
        items = extract_module(server, sample + "\n" + (tutorial_ops or ""), SERVER_TYPES, SERVER_CALLS)
        for name in (*SERVER_CALLS, *SERVER_TYPES):
            title = f"Driver::{name}" if name in SERVER_CALLS else f"server::{name}"
            exports["server-" + name] = (title, items[name])
        articles.append("<details><summary>Server setup and executable tests</summary>"
                        f"<pre>{escape(sample)}</pre></details>")
    if catalog is not None:
        items = extract_catalog(catalog, tutorial)
        for name in (*CATALOG_CALLS, *CATALOG_TYPES):
            title = f"catalog::{name}"
            if name in CATALOG_CALLS and name != "freeze":
                owner = {"new": "Context", "cancelled": "Context", "invoke": "Permit"}.get(name, "Catalog")
                title = f"{owner}::{name}"
            exports[name] = (title, items[name])
        articles.append("<details><summary>Complete local tutorial and synthetic host policy</summary>"
                        f"<pre>{escape(tutorial)}</pre></details>")
    for name, item in extract(source, demo).items():
        exports[name] = (f"stock::{name} · {EXPORTS[name]}", item)
    for name, (title, (summary, signature, contract, sections)) in exports.items():
        links.append(f'<a href="#{name}">{title}</a>')
        body = [f'<article id="{name}"><h2>{title}</h2><p>{escape(summary)}</p>',
                f"<pre>{escape(signature)}</pre>"]
        if contract:
            body.append(f"<h3>Contract</h3><pre>{escape(contract)}</pre>")
        for heading, detail in sections.items():
            tag = "pre" if heading == "Example" else "p"
            body.append(f"<h3>{heading}</h3><{tag}>{escape(detail)}</{tag}>")
        articles.append("".join(body) + "</article>")
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Client, server, interactions, extensions, primitives, schema, catalog, testing and stock API · Prism MCP Rattle</title>
<style>
body{{margin:0 auto;padding:3rem 5%;max-width:50rem;color:#162b39;background:#f7faf9;font:17px/1.55 system-ui}}
header,footer{{color:#34596a;font-size:.9rem;border-top:1px solid #9cb4bd;padding-top:1rem}}
h2{{font:600 clamp(1.2rem,4vw,2rem) monospace;overflow-wrap:anywhere}}h3{{font-size:1.15rem;margin:2rem 0 .4rem}}
pre{{background:#102b36;color:#ecfff9;padding:1.25rem;border-radius:.5rem;white-space:pre-wrap;overflow-wrap:anywhere}}
p{{margin:.25rem 0 1rem}}a{{color:#116656}}article,footer{{margin-top:3rem}}
</style>
<header>PrismWorks &nbsp; / &nbsp; Prism MCP Rattle &nbsp; / &nbsp; Research preview</header>
<main><h1>Client, server, interactions, primitives, schema, catalog, testing and stock API</h1><p><strong>{escape(status)}</strong></p>
<nav>{" · ".join(links)}</nav><p>Client, server, primitive, schema and catalog APIs have executable tests. Only the two stock decisions carry proof contracts.</p>{"".join(articles)}</main>
<footer>Local snapshot · Rebuild after edits. Experimental API. See docs/stability.md in the source package for coverage and migration limits.</footer>
</html>
"""


def page_for(files):
    expected = {path for path in SOURCES if path.startswith("src/")} | {"src/lib.rt"}
    if {f"src/{p.name}" for p in (ROOT / "src").iterdir()} != expected:
        raise ValueError("Review coverage for new source modules")
    if re.findall(r"(?m)^ *pub\b.*", files["src/lib.rt"].decode()) != ["pub mod interactions;", "pub mod primitives;", "pub mod client;", "pub mod extensions;", "pub mod server;", "pub mod schema;", "pub mod catalog;", "pub mod stock;", "pub mod testing;"]:
        raise ValueError("Review public exports")
    return render(files["src/stock.rt"].decode(), files["src/main.rt"].decode(), evidence(files),
                  files["src/catalog.rt"].decode(), files["src/catalog_demo.rt"].decode(),
                  files["src/server.rt"].decode(), files["src/server_demo.rt"].decode(),
                  files["src/client.rt"].decode(),
                  files["src/client_demo.rt"].decode() + "\n" + files["src/client_tests.rt"].decode(),
                  files["src/testing.rt"].decode(), files["src/schema.rt"].decode(), files["src/schema_tests.rt"].decode(),
                  files["src/primitives.rt"].decode(), files["src/primitive_demo.rt"].decode() + "\n" + files["src/paging_tests.rt"].decode()
                  + "\n" + files["src/interaction_tests.rt"].decode() + "\n" + files["src/extension_tests.rt"].decode(),
                  files["src/interactions.rt"].decode(), files["src/extensions.rt"].decode())


def generate():
    output = ROOT / "build/api/index.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.unlink(missing_ok=True)
    output.write_text(page_for(snapshot()), encoding="utf-8")
    print("Wrote build/api/index.html")


if __name__ == "__main__":
    try:
        generate()
    except (ValueError, OSError) as error:
        sys.exit(str(error))
