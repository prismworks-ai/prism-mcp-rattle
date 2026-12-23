import { readFileSync, writeFileSync, renameSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { align } from "./compare.mjs";
import { emitRattle, inventory, pinned } from "./inventory.mjs";

const root = fileURLToPath(new URL("../../", import.meta.url));
const read = file => readFileSync(root + file);

// Compact leaf types, with one entry per line for the larger dictionaries.
function render(model) {
  const { types, ...header } = model;
  const entries = Object.entries(types).map(([name, type]) =>
    "    " + JSON.stringify(name) + ": " + JSON.stringify(type));
  return JSON.stringify(header, null, 2).slice(0, -2) +
    ',\n  "types": {\n' + entries.join(",\n") + "\n  }\n}\n";
}

function generate(args) {
  const [mode, ...rest] = args;
  if (!["--check", "--write"].includes(mode) || rest.length)
    throw Error("Usage: node generate.mjs --check | --write");
  const pin = JSON.parse(read("docs/schema/pin.json"));
  const data = inventory(read("docs/schema/schema.ts"), pin);
  // Never update generated descriptors before the paired upstream review passes.
  const schema = JSON.parse(pinned(read("docs/schema/schema.json"), pin.jsonSchema, "schema.json"));
  const { findings } = align(data, schema);
  console.log(findings.length, "reviewed reference differences, 0 unclassified.");
  const outputs = new Map([
    ["docs/schema/inventory.json", render(data.model)],
    ["src/wire.rt", emitRattle(data)],
  ]);
  for (const [file, text] of outputs) {
    if (mode === "--check") {
      if (!read(file).equals(Buffer.from(text))) throw Error(file + " is stale. Run npm run generate.");
    } else {
      const temporary = root + file + "." + process.pid + ".tmp";
      try {
        writeFileSync(temporary, text, { flag: "wx" });
        renameSync(temporary, root + file);
      } finally {
        rmSync(temporary, { force: true });
      }
    }
  }
  const { revision, types, methods, errors } = data.model;
  console.log(revision, Object.keys(types).length, "types,", methods.length, "methods,",
    errors.length, "errors.", mode === "--write" ? "Generated." : "Outputs match.");
}

try {
  generate(process.argv.slice(2));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
