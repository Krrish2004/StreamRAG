// Every in-project call in a TypeScript package, resolved by the TypeScript type checker.
// Usage: node truth_typescript.js <source dir> <out.json>
// Same output as truth_python.py. A caller is the class member or file-level declaration around the call.
const fs = require("fs");
const path = require("path");
const ts = require("../../parsers/typescript/node_modules/typescript");

const root = path.resolve(process.argv[2]);
const rel = (f) => path.relative(root, f);

function sources(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) return e.name === "node_modules" ? [] : sources(p);
    const skip = /\.(test|spec|d)\.tsx?$/.test(e.name) || /tests?\//.test(rel(p));
    return /\.tsx?$/.test(e.name) && !skip ? [p] : [];
  });
}

const files = sources(root);
const project = new Set(files);
const program = ts.createProgram(files, {
  noEmit: true, strict: true, skipLibCheck: true, allowImportingTsExtensions: true,
  target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.ReactJSX,
});
const checker = program.getTypeChecker();
const isFunction = (n) => n && (ts.isArrowFunction(n) || ts.isFunctionExpression(n));

function callable(d) {
  return ts.isFunctionDeclaration(d) || ts.isMethodDeclaration(d) || ts.isClassDeclaration(d) ||
    (ts.isVariableDeclaration(d) && isFunction(d.initializer) && ts.isSourceFile(d.parent.parent.parent));
}

function caller(node) {
  for (let p = node.parent; p && p.parent; p = p.parent) {
    const up = p.parent;
    if (ts.isClassElement(p) && ts.isClassDeclaration(up) && ts.isSourceFile(up.parent)) {
      return ts.isMethodDeclaration(p) || ts.isAccessor(p) ? p.name.getText() : up.name?.text;
    }
    if (ts.isVariableDeclaration(p) && ts.isVariableStatement(up.parent) && ts.isSourceFile(up.parent.parent)) {
      return ts.isIdentifier(p.name) ? p.name.text : "<module>";
    }
    if (ts.isSourceFile(up)) return p.name?.text ?? "<module>";
  }
  return "<module>";
}

const calls = new Set();
function visit(file, node) {
  if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
    const f = node.expression;
    let symbol = checker.getSymbolAtLocation(ts.isPropertyAccessExpression(f) ? f.name : f);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    const target = symbol?.declarations?.find((d) => project.has(d.getSourceFile().fileName) && callable(d));
    if (target) calls.add(JSON.stringify([rel(target.getSourceFile().fileName), symbol.name, rel(file), caller(node)]));
  }
  ts.forEachChild(node, (c) => visit(file, c));
}
for (const f of files) visit(f, program.getSourceFile(f));
fs.writeFileSync(process.argv[3], JSON.stringify({ files: files.map(rel), calls: [...calls].map(JSON.parse) }));
