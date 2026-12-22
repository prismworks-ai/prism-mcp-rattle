import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { parse } from "./parse.mjs";
import { emitRattle, inventory, pinned } from "./inventory.mjs";
import { compare } from "./compare.mjs";

const read = name => readFileSync(new URL("../../docs/schema/" + name, import.meta.url));
const bytes = read("schema.ts");
const pin = JSON.parse(read("pin.json"));
const data = inventory(bytes, pin);
const { types, methods, errors } = data.model;

test("all exported types, constants and method categories are present", () => {
  assert.equal(Object.keys(types).length, 155);
  assert.equal(Object.keys(data.model.constants).length, 10);
  assert.equal(new Set(methods.map(m => m.method)).size, 21);
  assert.deepEqual(["request", "notification", "embedded"].map(kind =>
    methods.filter(m => m.kind === kind).length), [10, 8, 3]);
  assert.deepEqual(methods.find(m => m.method === "notifications/cancelled").senders, ["client", "server"]);
  assert.ok(methods.filter(m => m.kind === "notification").every(m => !m.results));
  assert.deepEqual(methods.filter(m => m.deprecated).map(m => m.method).sort(),
    ["notifications/message", "roots/list", "sampling/createMessage"]);
  assert.equal(types.RequestMetaObject.fields.find(f => f.name.endsWith("/logLevel")).deprecated, true);
  assert.equal(types.CallToolRequest.at, "1886:1");
});

test("typed IDs, open discriminants, null and recursive objects stay distinct", () => {
  assert.deepEqual(types.RequestId.alias.union, ["string", "number"]);
  assert.deepEqual(types.ResultType.alias.union, [{ literal: "complete" }, { literal: "input_required" }, "string"]);
  assert.ok(types.JSONValue.alias.union.some(t => t.literal === null));
  assert.deepEqual(types.JSONObject.alias.index, { ref: "JSONValue" });
  assert.deepEqual(types.JSONArray.alias.array, { ref: "JSONValue" });
  assert.equal(types.CallToolResult.fields.find(f => f.name === "structuredContent").type, "unknown");
});

test("multiple inheritance and optional properties survive resolution", () => {
  const names = name => data.resolved.get(name).fields.map(f => f.name + (f.optional ? "?" : ""));
  assert.deepEqual(names("CallToolRequestParams"),
    ["_meta", "inputResponses?", "requestState?", "name", "arguments?"]);
  assert.deepEqual(names("ListToolsRequest").sort(), ["id", "jsonrpc", "method", "params"]);
  assert.ok(names("ListToolsResult").includes("ttlMs"));
  assert.ok(names("ListToolsResult").includes("nextCursor?"));
  assert.deepEqual(data.resolved.get("ClientResult"), data.resolved.get("Result"));
});

test("wire response alternatives and embedded input pairs are separate", () => {
  assert.deepEqual(methods.find(m => m.method === "tools/call").results,
    ["CallToolResult", "InputRequiredResult"]);
  const embedded = methods.find(m => m.method === "elicitation/create");
  assert.equal(embedded.kind, "embedded");
  assert.deepEqual(embedded.results, ["ElicitResult"]);
  assert.equal(embedded.response, undefined);
});

test("Omit, intersections and typeof preserve error code and payload requirements", () => {
  assert.equal(errors.length, 8);
  const error = errors.find(e => e.code === -32022);
  assert.ok(error.dataRequired);
  assert.deepEqual(error.data.fields.map(f => f.name).sort(), ["requested", "supported"]);
  assert.equal(errors.find(e => e.code === -32020).data, "unknown");
  const fields = data.resolved.get(error.declaration).fields;
  assert.deepEqual(fields.map(f => f.name), ["jsonrpc", "id", "error"]);
  assert.equal(fields[1].optional, true);
  assert.equal(fields[2].type.intersection[1].fields[0].type.literal, -32022);
});

test("unsupported or ambiguous source fails with file and span, never executes", () => {
  for (const bad of [
    "export const version = globalThis.prismExecuted = true;",
    "export const n = 9007199254740993;",
    "export interface Bad { f(): void }",
    "export type A = { [K in string]: string };",
    "export type A = Foo;",
    "export type A<T> = T;",
    "export type A = A;",
    "export interface A extends B {} export interface B extends A {}",
    "export interface A { x: string; x: number; }",
    "export const A = 1; export type A = string;",
    "export interface A { name: }",
    "export interface A { a: string } export interface B extends Omit<A,'b'> {}",
    "import { x } from './elsewhere';",
    '/// <reference path="other.ts" />\nexport type A = string;',
  ]) assert.throws(() => parse(bad, "bad.ts"), /bad\.ts:\d+:\d+-\d+:\d+:/, bad);
  assert.equal(globalThis.prismExecuted, undefined);
});

test("reject changed bytes and revision before producing code", () => {
  assert.throws(() => inventory(Buffer.concat([bytes, Buffer.from(" ")]), pin), /digest mismatch/);
  assert.throws(() => inventory(bytes, { ...pin, revision: "next" }), /revision/);
  assert.throws(() => pinned(Buffer.from("bad"), pin.jsonSchema, "schema.json"), /digest mismatch/);
});

test("re-pinning alone cannot hide duplicate or unclassified methods", () => {
  for (const [before, after, pattern] of [
    ['method: "tools/list"', 'method: "tools/call"', /Duplicate method/],
    ["  | DiscoverRequest\n", "", /unclassified method/],
    ["result: CallToolResult | InputRequiredResult", "result: InputRequiredResult", /missing CallToolResult/],
  ]) {
    const modified = Buffer.from(bytes.toString().replace(before, after));
    const typescript = createHash("sha256").update(modified).digest("hex");
    assert.throws(() => inventory(modified, { ...pin, typescript }), pattern);
  }
});

test("deterministic outputs and only the ten supported descriptors", () => {
  const again = inventory(bytes, pin);
  assert.deepEqual(again.model, data.model);
  assert.deepEqual(JSON.parse(read("inventory.json")), JSON.parse(JSON.stringify(data.model)));
  const code = emitRattle(again);
  assert.equal(code, emitRattle(data));
  assert.deepEqual([...code.matchAll(/"([^"]+)" => Some/g)].map(match => match[1]),
    ["server/discover", "tools/list", "tools/call",
    "resources/list", "resources/templates/list", "resources/read", "prompts/list", "prompts/get", "completion/complete", "subscriptions/listen"]);
  again.resolved.get("CallToolRequestParams").fields[0].name = 'bad"label';
  assert.throws(() => emitRattle(again), /Unsupported generated/);
});

test("structural review reports narrowing, missing null and erased open alternatives", () => {
  const model = { types: { ID: {}, Tag: {} } };
  const resolved = new Map([["ID", { union: ["string", "number", { literal: null }] }],
    ["Tag", { union: [{ literal: "ok" }, "string"] }]]);
  const defs = { ID: { type: ["string", "integer"] }, Tag: { type: "string" } };
  assert.deepEqual(compare({ model, resolved }, defs), [
    "ID: explicit null absent from JSON Schema", "ID: number narrowed to integer",
    "Tag: open string loses named alternatives",
  ]);
  assert.throws(() => compare({ model, resolved }, { ...defs, Extra: {} }), /\$defs/);
  assert.throws(() => compare({ model, resolved }, { ...defs, Tag: { type: "string", enum: ["ok"] } }),
    /open string/);
});

test("structural review rejects drift in fields, required sets, literals and references", () => {
  const model = { types: { Item: {} } };
  const resolved = new Map([["Item", { fields: [{ name: "id", type: { literal: 7 } }] }]]);
  const item = { type: "object", required: ["id"], properties: { id: { const: 7 } } };
  assert.deepEqual(compare({ model, resolved }, { Item: item }), []);
  for (const bad of [{ properties: {} }, { required: [] }, { properties: { id: { const: 8 } } },
    { $ref: "#/$defs/Item" }, { $ref: "http://example.invalid" }])
    assert.throws(() => compare({ model, resolved }, { Item: { ...item, ...bad } }), /Item/);
});
