import ts from "typescript-ast";
import { createHash } from "node:crypto";
import { parse } from "./parse.mjs";

export function pinned(bytes, digest, file) {
  if (createHash("sha256").update(bytes).digest("hex") !== digest)
    throw Error(file + ": digest mismatch, review docs/schema/pin.json");
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

function refs(type, label) {
  return (type?.union ?? [type]).map(member => {
    if (!member?.ref || member.omit !== undefined) throw Error(label + ": expected named alternatives");
    return member.ref;
  });
}

function field(shape, key) {
  return shape?.fields?.find(f => f.name === key);
}

// The schema pairs request and result names by convention. Require the paired
// symbol and the matching union membership instead of guessing at missing data.
export function inventory(bytes, pin) {
  if (ts.version !== "5.9.3") throw Error("Wrong TypeScript version. Run npm ci in tools/schema.");
  const source = pinned(bytes, pin.typescript, "docs/schema/schema.ts");
  const { types, constants, resolved } = parse(source);
  if (constants.LATEST_PROTOCOL_VERSION?.value !== pin.revision)
    throw Error("Protocol revision does not match pin");
  const methods = [];
  const names = new Set();
  const entries = new Map();
  const groups = [
    ["ClientRequest", "request", "client"],
    ["ClientNotification", "notification", "client"],
    ["ServerNotification", "notification", "server"],
    ["InputRequest", "embedded", "server"],
  ];
  const resultSets = { request: new Set(), embedded: new Set() };
  for (const [group, kind, sender] of groups) {
    for (const name of refs(types[group]?.alias, group)) {
      const shape = resolved.get(name);
      const method = field(shape, "method");
      const label = method?.type.literal;
      const params = field(shape, "params");
      if (typeof label !== "string" || method.optional || !params)
        throw Error(name + ": expected a literal method and declared params");
      const previous = entries.get(name);
      if (previous && kind === "notification" && previous.kind === kind && !previous.senders.includes(sender)) {
        previous.senders.push(sender);
        continue;
      }
      if (names.has(label)) throw Error("Duplicate method " + label);
      names.add(label);
      const entry = { method: label, kind, senders: [sender], declaration: name,
        ...(types[name].deprecated && { deprecated: true }) };
      if (kind !== "notification") {
        if (!name.endsWith("Request")) throw Error(name + ": unrecognized request name");
        const result = name.slice(0, -"Request".length) + "Result";
        if (kind === "request") {
          entry.response = result + "Response";
          const value = field(resolved.get(entry.response), "result");
          if (!value || value.optional) throw Error(name + ": missing required response result");
          entry.results = refs(value.type, entry.response);
          if (!entry.results.includes(result)) throw Error(name + ": missing " + result);
        } else {
          entry.results = [result];
        }
        for (const member of entry.results) resultSets[kind].add(member);
      }
      methods.push(entry);
      entries.set(name, entry);
    }
  }
  for (const [name, declaration] of Object.entries(types)) {
    if (declaration.bases && field(resolved.get(name), "method")?.type.literal && !entries.has(name))
      throw Error(name + ": unclassified method");
  }
  resultSets.request.add("EmptyResult");
  for (const [group, kind] of [["ServerResult", "request"], ["InputResponse", "embedded"]]) {
    const actual = refs(types[group].alias, group).sort();
    if (JSON.stringify(actual) !== JSON.stringify([...resultSets[kind]].sort()))
      throw Error(group + ": result membership changed");
  }
  const errors = [];
  for (const [name, declaration] of Object.entries(types)) {
    const shape = resolved.get(name);
    const error = field(shape, "error")?.type;
    const detail = error?.intersection?.find(part => part.fields);
    const code = field(detail ?? shape, "code")?.type;
    if (!code?.constant) continue;
    if (!Number.isSafeInteger(code.literal) || errors.some(e => e.code === code.literal))
      throw Error(name + ": invalid or duplicate error code");
    const data = field(detail ?? shape, "data") ?? field(resolved.get("Error"), "data");
    errors.push({ declaration: name, constant: code.constant, code: code.literal,
      data: data?.type ?? null, dataRequired: !!data && !data.optional, at: declaration.at });
  }
  for (const [name, item] of Object.entries(constants)) {
    if (typeof item.value === "number" && !errors.some(e => e.constant === name))
      throw Error(name + ": unclassified numeric constant");
  }
  const model = { format: 1, revision: pin.revision, source: pin.typescript, parser: ts.version,
    constants, methods, errors, types };
  return { model, resolved };
}

export const preview = ["server/discover", "tools/list", "tools/call",
    "resources/list", "resources/templates/list", "resources/read", "prompts/list", "prompts/get", "completion/complete", "subscriptions/listen"];

export function emitRattle({ model, resolved }) {
  const variants = [];
  const cases = [];
  // Emit only identifiers and protocol labels from a narrow ASCII alphabet.
  function text(value) {
    if (typeof value !== "string" || !/^[A-Za-z0-9_.\/-]+$/.test(value))
      throw Error("Unsupported generated protocol label");
    return JSON.stringify(value);
  }
  const list = values => "&[" + values.map(text).join(", ") + "]";
  for (const label of preview) {
    const entry = model.methods.find(m => m.method === label);
    if (!entry || entry.kind !== "request" || entry.deprecated)
      throw Error("Preview method missing or deprecated: " + label);
    const variant = entry.declaration.replace(/Request$/, "");
    const params = field(resolved.get(entry.declaration), "params");
    const fields = resolved.get(params?.type.ref)?.fields;
    if (!/^[A-Z][A-Za-z0-9]*$/.test(variant) || !fields || params.optional)
      throw Error("Unsupported request shape: " + label);
    const names = optional => fields.filter(f => f.optional === optional).map(f => f.name);
    variants.push("    " + variant + ",");
    cases.push([
      "        " + text(label) + " => Some(Descriptor {",
      "            method: Method::" + variant + ",",
      "            required: " + list(names(false)) + ",",
      "            optional: " + list(names(true)) + ",",
      "            results: " + list(entry.results) + ",",
      "        }),",
    ].join("\n"));
  }
  return [
    "//! Generated from docs/schema/schema.ts by tools/schema. Run npm run generate there.",
    "//! Source SHA-256 " + model.source,
    "//! Internal request metadata only. No decoding, validation or dispatch.",
    "#![dialect(Rust)]", "",
    "pub(super) const REVISION: &str = " + text(model.revision) + ";", "",
    "#[derive(Debug, PartialEq)]",
    "pub(super) enum Method {", ...variants, "}", "",
    "pub(super) struct Descriptor {",
    "    pub(super) method: Method,",
    "    pub(super) required: &'static [&'static str],",
    "    pub(super) optional: &'static [&'static str],",
    "    pub(super) results: &'static [&'static str],",
    "}", "",
    "pub(super) fn describe(name: &str) -> Option<Descriptor> {",
    "    match name {", ...cases, "        _ => None,", "    }", "}", "",
  ].join("\n");
}
