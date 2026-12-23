// Hand-reviewed against the dated protocol. Never generate this list from a diff.
const integer = "number narrowed to integer";
const open = "open string loses named alternatives";
const cacheable = ["CacheableResult", "DiscoverResult", "ListPromptsResult",
  "ListResourcesResult", "ListResourceTemplatesResult", "ListToolsResult", "ReadResourceResult"];
const results = [...cacheable, "CallToolResult", "ClientResult", "CompleteResult", "EmptyResult",
  "GetPromptResult", "InputRequiredResult", "PaginatedResult", "Result", "SubscriptionsListenResult"];

const rules = [
  [integer, ["RequestId", "ProgressToken"], "string or integer token, preserve identity"],
  [integer, ["Error.code"], "integer error code"],
  [integer, cacheable.map(name => name + ".ttlMs"), "nonnegative integer milliseconds"],
  [integer, ["Resource.size", "ResourceLink.size", "CompleteResult.completion.total"],
    "nonnegative integer count"],
  [integer, ["CreateMessageRequestParams.maxTokens"], "integer subject to the sampling limit"],
  [integer, ["StringSchema.minLength", "StringSchema.maxLength",
    "TitledMultiSelectEnumSchema.minItems", "TitledMultiSelectEnumSchema.maxItems",
    "UntitledMultiSelectEnumSchema.minItems", "UntitledMultiSelectEnumSchema.maxItems"],
    "nonnegative JSON Schema count"],
  [integer, ["ElicitResult.content[]"], "allow numbers, then validate the requested field"],
  [integer, ["JSONValue"], "allow JSON numbers recursively"],
  ["explicit null absent from JSON Schema", ["JSONValue"], "allow explicit null recursively"],
  [open, ["ResultType", ...results.map(name => name + ".resultType")],
    "open string shape, dispatch only recognized results"],
  [open, ["CreateMessageResult.stopReason"], "open string, no dispatch authority"],
];

export function review(findings) {
  const decisions = new Map();
  for (const [kind, paths, rule] of rules) {
    for (const path of paths) {
      const key = path + ": " + kind;
      if (decisions.has(key)) throw Error("Duplicate review: " + key);
      decisions.set(key, rule);
    }
  }
  const pending = new Map(decisions);
  for (const key of findings) {
    if (!pending.delete(key)) throw Error("Unexpected or duplicate difference: " + key);
  }
  if (pending.size) throw Error("Stale schema review: " + [...pending.keys()].join(", "));
  return decisions;
}

function alternatives(type, names) {
  const values = type.union.map(t => t.literal ?? t);
  if (JSON.stringify(values) !== JSON.stringify([...names, "string"]))
    throw Error("Review changed open string alternatives: " + values.join(", "));
  return names;
}

// Derive a structural schema without editing the upstream reference or
// narrowing extensible strings to an enum. Runtime policy is a separate check.
export function alignedSchema(source, raw) {
  const schema = structuredClone(raw);
  const defs = schema.$defs;
  const numberUnion = union => {
    const branch = union.anyOf.find(s => Array.isArray(s.type) && s.type.includes("integer"));
    if (!branch) throw Error("Expected generated integer branch");
    branch.type = branch.type.map(t => t === "integer" ? "number" : t);
    return branch;
  };
  numberUnion(defs.JSONValue).type.push("null");
  numberUnion(defs.ElicitResult.properties.content.additionalProperties);
  // Do not overwrite or lose an upstream bound after a revision change.
  for (const name of cacheable) {
    if (defs[name].properties.ttlMs.minimum !== 0) throw Error("Review ttlMs minimum on " + name);
  }
  function nonnegative(field, path) {
    if (Object.hasOwn(field, "minimum") || Object.hasOwn(field, "exclusiveMinimum"))
      throw Error("Review changed lower bound on " + path);
    field.minimum = 0;
  }
  // Lengths, selection counts and byte counts cannot be negative. Keep
  // implementation budgets separate from these structural constraints.
  for (const [name, keys] of [
    ["StringSchema", ["minLength", "maxLength"]],
    ["TitledMultiSelectEnumSchema", ["minItems", "maxItems"]],
    ["UntitledMultiSelectEnumSchema", ["minItems", "maxItems"]],
    ["Resource", ["size"]], ["ResourceLink", ["size"]],
  ]) {
    for (const key of keys) nonnegative(defs[name].properties[key], name + "." + key);
  }
  nonnegative(defs.CompleteResult.properties.completion.properties.total, "CompleteResult.completion.total");
  const tags = alternatives(source.resolved.get("ResultType"), ["complete", "input_required"]);
  defs.ResultType.examples = tags;
  for (const name of results) {
    const type = source.resolved.get(name).fields.find(f => f.name === "resultType").type;
    if (type.ref !== "ResultType") throw Error("Review resultType inheritance on " + name);
    // EmptyResult and ClientResult refer to Result rather than copying its fields.
    if (defs[name].$ref !== "#/$defs/Result") defs[name].properties.resultType.examples = tags;
  }
  const stop = source.resolved.get("CreateMessageResult").fields.find(f => f.name === "stopReason");
  defs.CreateMessageResult.properties.stopReason.examples =
    alternatives(stop.type, ["endTurn", "stopSequence", "maxTokens", "toolUse"]);
  schema.$comment = "PrismWorks derived schema for MCP " + source.model.revision +
    ". Structural checks only. Validate result tags, submitted forms and request correlation separately.";
  return schema;
}
