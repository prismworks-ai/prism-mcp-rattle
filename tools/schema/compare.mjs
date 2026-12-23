import { pathToFileURL } from "node:url";
import { readFileSync } from "node:fs";
import { alignedSchema, review } from "./alignment.mjs";
import { inventory, pinned } from "./inventory.mjs";

// Structural review only. This does not implement a JSON Schema validator.
export function compare({ model, resolved }, definitions) {
  const findings = [];
  function same(path, expected, actual) {
    const sorted = items => JSON.stringify([...items].sort());
    if (sorted(expected) !== sorted(actual))
      throw Error(path + ": expected " + sorted(expected) + ", found " + sorted(actual));
  }
  function dereference(schema, path) {
    const seen = new Set();
    while (schema?.$ref) {
      const key = schema.$ref;
      if (!key.startsWith("#/$defs/") || seen.has(key) || !Object.hasOwn(definitions, key.slice(8)))
        throw Error(path + ": invalid local reference " + key);
      seen.add(key);
      schema = definitions[key.slice(8)];
    }
    return schema;
  }
  function alternatives(type, active) {
    if (type.union) return type.union.flatMap(part => alternatives(part, active));
    if (type.array) return ["array:" + (type.array.ref ? "#/$defs/" + type.array.ref : type.array)];
    if (type.literal === null) return ["null"];
    if (!type.ref) return [type];
    if (active.has(type.ref)) throw Error("Recursive union " + type.ref);
    const alias = model.types[type.ref]?.alias;
    if (!alias || alias.fields) return ["#/$defs/" + type.ref];
    return alternatives(alias, new Set([...active, type.ref]));
  }
  function inspect(type, raw, path) {
    const schema = dereference(raw, path);
    if (!schema) throw Error(path + ": missing definition");
    if (type.fields) {
      if (schema.type !== "object") throw Error(path + ": expected object");
      const properties = schema.properties ?? {};
      same(path + ".properties", type.fields.map(f => f.name), Object.keys(properties));
      same(path + ".required", type.fields.filter(f => !f.optional).map(f => f.name), schema.required ?? []);
      for (const f of type.fields) inspect(f.type, properties[f.name], path + "." + f.name);
      if (type.index) inspect(type.index, schema.additionalProperties ?? {}, path + "[]");
    } else if (type.intersection) {
      if (schema.allOf?.length !== type.intersection.length) throw Error(path + ": expected allOf");
      type.intersection.forEach((part, i) => inspect(part, schema.allOf[i], path + ".allOf[" + i + "]"));
    } else if (type.array) {
      if (schema.type !== "array") throw Error(path + ": expected array");
      inspect(type.array, schema.items, path + "[]");
    } else if (type.ref) {
      if (raw.$ref !== "#/$defs/" + type.ref) {
        const target = resolved.get(type.ref);
        if (typeof target !== "string" && !target?.union) throw Error(path + ": expected " + type.ref);
        inspect(target, schema, path);
      }
    } else if (Object.hasOwn(type, "literal")) {
      if (schema.const !== type.literal) throw Error(path + ": changed literal");
    } else if (type === "number" && schema.type === "integer") {
      findings.push(path + ": number narrowed to integer");
    } else if (typeof type === "string") {
      if (!["any", "unknown"].includes(type) && schema.type !== type)
        throw Error(path + ": expected " + type);
    } else if (type.union) {
      if (type.union.every(t => typeof t.literal === "string")) {
        same(path + ".enum", type.union.map(t => t.literal), schema.enum ?? []);
      } else if (type.union.includes("string") && type.union.some(t => typeof t.literal === "string")) {
        if (schema.type !== "string" || schema.enum || Object.hasOwn(schema, "const"))
          throw Error(path + ": expected open string discriminant");
        findings.push(path + ": open string loses named alternatives");
      } else {
        // The JSON generator flattens nested unions and sometimes inlines arrays.
        const expected = alternatives(type, new Set());
        const actual = (schema.anyOf ?? [schema]).flatMap(branch => {
          if (branch.$ref) return [branch.$ref];
          if (branch.type === "array") return ["array:" + (branch.items.$ref ?? branch.items.type)];
          return branch.type ?? [];
        });
        if (expected.includes("number") && actual.includes("integer")) {
          actual[actual.indexOf("integer")] = "number";
          findings.push(path + ": number narrowed to integer");
        }
        if (expected.includes("null") && !actual.includes("null")) {
          actual.push("null");
          findings.push(path + ": explicit null absent from JSON Schema");
        }
        same(path + ".union", expected, actual);
      }
    }
  }
  same("$defs", Object.keys(model.types), Object.keys(definitions));
  for (const [name, type] of resolved) inspect(type, definitions[name], name);
  return findings.sort();
}

export function align(source, schema) {
  const findings = compare(source, schema.$defs);
  const decisions = review(findings);
  const aligned = alignedSchema(source, schema);
  return { findings, decisions, aligned };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const [arg, ...rest] = process.argv.slice(2);
    if (rest.length || (arg?.startsWith("-") && arg !== "--emit"))
      throw Error("Usage: node compare.mjs [path/to/schema.json | --emit]");
    const read = name => readFileSync(new URL("../../docs/schema/" + name, import.meta.url));
    const pin = JSON.parse(read("pin.json"));
    const source = inventory(read("schema.ts"), pin);
    const bytes = arg && arg !== "--emit" ? readFileSync(arg) : read("schema.json");
    const schema = JSON.parse(pinned(bytes, pin.jsonSchema, "schema.json"));
    const { findings, decisions, aligned } = align(source, schema);
    if (arg === "--emit") {
      console.log(JSON.stringify(aligned, null, 2));
    } else {
      console.log("Structural comparison complete.", findings.length, "reviewed differences, 0 unclassified.");
      for (const finding of findings) console.log("  " + finding + " -> " + decisions.get(finding));
    }
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
