import ts from "typescript-ast";

const primitives = new Map(["String", "Number", "Boolean", "Any", "Unknown"]
  .map(name => [ts.SyntaxKind[name + "Keyword"], name.toLowerCase()]));

// Accept only the declaration subset used by this revision. Never transpile,
// import, evaluate or follow dependencies from the supplied TypeScript.
export function parse(source, path = "docs/schema/schema.ts") {
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TS);
  function position(offset) {
    const { line, character } = file.getLineAndCharacterOfPosition(offset);
    return (line + 1) + ":" + (character + 1);
  }
  function check(ok, node, message) {
    if (!ok) throw Error(path + ":" + position(node.getStart(file)) + "-" +
      position(node.end) + ": " + (message ?? "unsupported " + ts.SyntaxKind[node.kind]));
  }
  for (const diagnostic of file.parseDiagnostics) {
    throw Error(path + ":" + position(diagnostic.start) + "-" +
      position(diagnostic.start + diagnostic.length) + ": " +
      ts.flattenDiagnosticMessageText(diagnostic.messageText, " "));
  }
  check(!file.referencedFiles.length && !file.typeReferenceDirectives.length &&
    !file.libReferenceDirectives.length && !file.hasNoDefaultLib, file, "external directives");
  const declarations = new Map();
  const constants = Object.create(null);
  const types = Object.create(null);

  function info(node) {
    const data = { at: position(node.getStart(file)) };
    for (const tag of ts.getJSDocTags(node)) {
      if (tag.tagName.text === "deprecated") data.deprecated = true;
      if (tag.tagName.text === "internal") data.internal = true;
    }
    return data;
  }

  function literal(node) {
    if (ts.isStringLiteral(node)) return node.text;
    if (node.kind === ts.SyntaxKind.NullKeyword) return null;
    if (node.kind === ts.SyntaxKind.TrueKeyword) return true;
    if (node.kind === ts.SyntaxKind.FalseKeyword) return false;
    check(/^-?(0|[1-9][0-9]*)$/.test(node.getText(file)), node, "expected literal");
    const value = Number(node.getText(file));
    check(Number.isSafeInteger(value) && !Object.is(value, -0), node, "inexact integer");
    return value;
  }

  for (const node of file.statements) {
    check(node.modifiers?.length === 1 && node.modifiers[0].kind === ts.SyntaxKind.ExportKeyword,
      node, "expected exported declaration");
    let item = node;
    if (ts.isVariableStatement(node)) {
      const list = node.declarationList;
      check(list.flags & ts.NodeFlags.Const && list.declarations.length === 1, node, "expected one const");
      item = list.declarations[0];
      check(item.initializer && !item.type && !item.exclamationToken, item, "expected literal const");
    } else {
      check(ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node), node);
      check(!node.typeParameters, node, "generic declaration");
    }
    check(ts.isIdentifier(item.name), item);
    const name = item.name.text;
    check(!declarations.has(name) && !["Array", "Record", "Omit"].includes(name), item,
      "duplicate or reserved declaration " + name);
    declarations.set(name, node);
    if (ts.isVariableStatement(node)) constants[name] = { ...info(node), value: literal(item.initializer) };
  }

  function reference(node) {
    const id = node.typeName ?? node.expression;
    check(ts.isIdentifier(id), node);
    const args = node.typeArguments ?? [];
    if (id.text === "Array" && args.length === 1) return { array: type(args[0]) };
    if (id.text === "Record" && args.length === 2 && args[0].kind === ts.SyntaxKind.StringKeyword)
      return { fields: [], index: type(args[1]) };
    if (id.text === "Omit" && args.length === 2) {
      const base = type(args[0]);
      const key = type(args[1]);
      check(base.ref && typeof key.literal === "string", node, "unsupported Omit");
      return { ...base, omit: key.literal };
    }
    check(!args.length && declarations.has(id.text) && !(id.text in constants), node,
      "unknown or unsupported type " + id.text);
    return { ref: id.text };
  }

  function object(members) {
    const shape = { fields: [] };
    for (const member of members) {
      check(!member.modifiers && member.type, member);
      if (ts.isIndexSignatureDeclaration(member)) {
        const [key] = member.parameters;
        check(member.parameters.length === 1 && key.type?.kind === ts.SyntaxKind.StringKeyword &&
          ts.isIdentifier(key.name) && !key.questionToken && !key.dotDotDotToken && !key.initializer &&
          !key.modifiers && !shape.index, member, "expected a single string index");
        shape.index = type(member.type);
      } else {
        check(ts.isPropertySignature(member) && !member.initializer &&
          (ts.isIdentifier(member.name) || ts.isStringLiteral(member.name)), member);
        const name = member.name.text;
        check(!shape.fields.some(field => field.name === name), member, "duplicate field " + name);
        shape.fields.push({ name, ...info(member), optional: !!member.questionToken, type: type(member.type) });
      }
    }
    return shape;
  }

  function type(node) {
    if (primitives.has(node.kind)) return primitives.get(node.kind);
    if (ts.isParenthesizedTypeNode(node)) return type(node.type);
    if (ts.isTypeReferenceNode(node)) return reference(node);
    if (ts.isTypeQueryNode(node)) {
      const id = node.exprName;
      check(ts.isIdentifier(id) && !node.typeArguments && id.text in constants, node, "unknown constant");
      return { constant: id.text, literal: constants[id.text].value };
    }
    if (ts.isLiteralTypeNode(node)) return { literal: literal(node.literal) };
    if (ts.isArrayTypeNode(node)) return { array: type(node.elementType) };
    if (ts.isUnionTypeNode(node)) return { union: node.types.map(type) };
    if (ts.isIntersectionTypeNode(node)) return { intersection: node.types.map(type) };
    if (ts.isTypeLiteralNode(node)) return object(node.members);
    check(false, node);
  }

  for (const [name, node] of declarations) {
    if (ts.isInterfaceDeclaration(node)) {
      const bases = [];
      for (const clause of node.heritageClauses ?? []) {
        check(clause.token === ts.SyntaxKind.ExtendsKeyword, clause);
        bases.push(...clause.types.map(reference));
      }
      types[name] = { ...info(node), bases, ...object(node.members) };
    } else if (ts.isTypeAliasDeclaration(node)) {
      types[name] = { ...info(node), alias: type(node.type) };
    }
  }
  // Follow aliases and inheritance only. Recursive data references, including
  // JSONValue -> JSONObject -> JSONValue, remain symbolic.
  const resolved = new Map();
  const visiting = new Set();
  function resolve(name) {
    if (resolved.has(name)) return resolved.get(name);
    const node = declarations.get(name);
    check(!visiting.has(name), node, "circular alias or base " + name);
    visiting.add(name);
    const declaration = types[name];
    const shape = declaration.alias ?? declaration;
    let value = shape;
    if (shape.ref) {
      value = resolve(shape.ref);
      if (shape.omit !== undefined) value = omit(value, shape.omit, node);
    } else if (shape.bases) {
      const fields = new Map();
      let index;
      for (const base of shape.bases) {
        let parent = base.ref ? resolve(base.ref) : base;
        if (base.omit !== undefined) parent = omit(parent, base.omit, node);
        check(parent.fields, node, "expected object base");
        for (const field of parent.fields) {
          const previous = fields.get(field.name);
          check(!previous || (previous.optional === field.optional &&
            JSON.stringify(previous.type) === JSON.stringify(field.type)), node,
            "conflicting inherited field " + field.name);
          fields.set(field.name, field);
        }
        if (parent.index) {
          check(!index || JSON.stringify(index) === JSON.stringify(parent.index), node, "conflicting indexes");
          index = parent.index;
        }
      }
      for (const field of shape.fields) fields.set(field.name, field);
      value = { fields: [...fields.values()], index: shape.index ?? index };
    }
    visiting.delete(name);
    resolved.set(name, value);
    return value;
  }
  function omit(parent, key, node) {
    check(parent.fields?.some(field => field.name === key), node, "unknown Omit field " + key);
    return { ...parent, fields: parent.fields.filter(field => field.name !== key) };
  }
  for (const name of Object.keys(types)) resolve(name);
  return { constants, types, resolved };
}
