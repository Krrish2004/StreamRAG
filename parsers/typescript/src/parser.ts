/**
 * TypeScript/JavaScript entity extraction using the TypeScript Compiler API.
 *
 * Parses source files into an AST and extracts functions, classes, variables,
 * imports, and module-level code entities with hierarchical scoping,
 * call extraction, type reference extraction, and hash computation.
 */

import * as ts from 'typescript';
import { baseName, enclosingClass, findLocal, receiverType } from './receivers';
import * as crypto from 'crypto';

// ── Entity interface ────────────────────────────────────────────────────

export interface Entity {
    entity_type: 'function' | 'class' | 'variable' | 'import' | 'module_code';
    name: string;
    line_start: number;  // 1-indexed
    line_end: number;    // 1-indexed
    signature_hash: string;
    structure_hash: string;
    calls: string[];
    inherits: string[];
    type_refs: string[];
    decorators: string[];
    imports: [string, string][];  // [module, name]
    params: string[];
}

// ── Builtin filter sets ─────────────────────────────────────────────────

const TS_BUILTINS = new Set([
    "console", "window", "document", "navigator", "location", "history",
    "Math", "JSON", "Date", "RegExp", "Error", "Symbol", "Proxy", "Reflect",
    "Promise", "Array", "Map", "Set", "WeakMap", "WeakSet", "WeakRef",
    "Object", "Function", "Number", "String", "Boolean",
    "Int8Array", "Uint8Array", "Float32Array", "Float64Array",
    "ArrayBuffer", "SharedArrayBuffer", "DataView",
    "BigInt", "BigInt64Array", "BigUint64Array",
    "parseInt", "parseFloat", "isNaN", "isFinite", "encodeURI",
    "decodeURI", "encodeURIComponent", "decodeURIComponent",
    "setTimeout", "setInterval", "clearTimeout", "clearInterval",
    "requestAnimationFrame", "cancelAnimationFrame",
    "fetch", "alert", "confirm", "prompt", "atob", "btoa",
    "require", "module", "exports", "process", "Buffer", "global",
    "__dirname", "__filename",
    "undefined", "null", "NaN", "Infinity", "this", "super",
    "true", "false", "void", "typeof", "instanceof", "new", "delete",
    "Record", "Partial", "Required", "Readonly", "Pick", "Omit",
    "Exclude", "Extract", "NonNullable", "ReturnType", "Parameters",
    "ConstructorParameters", "InstanceType", "ThisParameterType",
    "Awaited", "Uppercase", "Lowercase", "Capitalize", "Uncapitalize",
    "keyof", "infer", "extends", "implements",
]);

const TS_COMMON_METHODS = new Set([
    "push", "pop", "shift", "unshift", "splice", "slice", "concat",
    "map", "filter", "reduce", "forEach", "find", "findIndex", "some",
    "every", "includes", "indexOf", "lastIndexOf", "flat", "flatMap",
    "sort", "reverse", "fill", "copyWithin", "entries", "keys", "values",
    "charAt", "charCodeAt", "split", "join", "replace", "replaceAll",
    "trim", "trimStart", "trimEnd", "padStart", "padEnd",
    "startsWith", "endsWith", "match", "search", "substring",
    "toLowerCase", "toUpperCase", "repeat", "normalize",
    "hasOwnProperty", "toString", "valueOf", "toJSON",
    "get", "set", "has", "delete", "clear", "add", "size",
    "then", "catch", "finally", "all", "race", "allSettled", "any",
    "resolve", "reject",
    "log", "warn", "error", "info", "debug", "trace", "table", "dir",
    "getElementById", "querySelector", "querySelectorAll",
    "addEventListener", "removeEventListener", "createElement",
    "appendChild", "removeChild", "setAttribute", "getAttribute",
    "classList", "style", "innerHTML", "textContent",
    "preventDefault", "stopPropagation",
    "parse", "stringify",
    "bind", "call", "apply", "next", "return", "throw",
    "emit", "on", "once", "off",
]);

const TS_TYPE_BUILTINS = new Set([
    "string", "number", "boolean", "void", "any", "unknown", "never",
    "null", "undefined", "object", "symbol", "bigint",
    "Promise", "Array", "Map", "Set", "Record", "Partial", "Required",
    "Readonly", "Pick", "Omit", "Exclude", "Extract", "NonNullable",
    "ReturnType", "Parameters", "InstanceType", "Awaited",
    "Iterable", "Iterator", "AsyncIterable", "AsyncIterator",
    "Generator", "AsyncGenerator", "IterableIterator",
    "ReadonlyArray", "ReadonlyMap", "ReadonlySet",
    "Function", "Object", "Number", "String", "Boolean", "Error",
    "Date", "RegExp", "Symbol", "Buffer",
    "HTMLElement", "Element", "Node", "Event", "EventTarget",
    "JSX", "React", "ReactNode", "ReactElement",
    "T", "K", "V", "U", "P", "R",
]);

// ── Hash utilities ──────────────────────────────────────────────────────

function sha256Short(text: string): string {
    return crypto.createHash('sha256').update(text).digest('hex').substring(0, 12);
}

// ── Script kind detection ───────────────────────────────────────────────

function getScriptKind(filePath: string): ts.ScriptKind {
    if (filePath.endsWith('.tsx')) return ts.ScriptKind.TSX;
    if (filePath.endsWith('.jsx')) return ts.ScriptKind.JSX;
    if (filePath.endsWith('.js') || filePath.endsWith('.mjs') || filePath.endsWith('.cjs')) {
        return ts.ScriptKind.JS;
    }
    return ts.ScriptKind.TS;
}

// ── Helpers ─────────────────────────────────────────────────────────────

function getLineNumber(sourceFile: ts.SourceFile, pos: number): number {
    return sourceFile.getLineAndCharacterOfPosition(pos).line + 1;  // 1-indexed
}

function getNodeText(node: ts.Node, sourceFile: ts.SourceFile): string {
    return node.getText(sourceFile);
}

function getFullNodeText(node: ts.Node, sourceFile: ts.SourceFile): string {
    return sourceFile.text.substring(node.getFullStart(), node.getEnd());
}

function scopedName(name: string, scope: string[]): string {
    if (scope.length === 0) return name;
    return scope.join('.') + '.' + name;
}

function isBuiltinCall(name: string): boolean {
    if (TS_BUILTINS.has(name)) return true;
    if (TS_COMMON_METHODS.has(name)) return true;
    const dotIdx = name.lastIndexOf('.');
    if (dotIdx >= 0) {
        const bare = name.substring(dotIdx + 1);
        if (TS_COMMON_METHODS.has(bare)) return true;
        const receiver = name.substring(0, dotIdx);
        if (TS_BUILTINS.has(receiver)) return true;
    }
    return false;
}

// ── Call extraction ─────────────────────────────────────────────────────

function extractCalls(node: ts.Node, sourceFile: ts.SourceFile): string[] {
    const calls = new Set<string>();

    function walkCalls(n: ts.Node): void {
        if (ts.isCallExpression(n) || ts.isNewExpression(n)) {
            const name = getCalleeName(n.expression, sourceFile);
            // Only an unknown receiver makes a common method name such as `get` ambiguous
            const plain = ts.isIdentifier(n.expression) || isTypedCall(n.expression);
            if (name && (plain ? !TS_BUILTINS.has(name.split('.')[0]) : !isBuiltinCall(name))) {
                calls.add(name);
            }
        }

        // Also detect JSX component usage as calls
        if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
            const tagName = n.tagName.getText(sourceFile);
            if (tagName && tagName[0] >= 'A' && tagName[0] <= 'Z' &&
                !TS_BUILTINS.has(tagName) && !TS_TYPE_BUILTINS.has(tagName)) {
                calls.add(tagName);
            }
        }

        ts.forEachChild(n, walkCalls);
    }

    walkCalls(node);
    return [...calls];
}

function isTypedCall(expr: ts.Expression): boolean {
    return ts.isPropertyAccessExpression(expr) &&
        (expr.expression.kind === ts.SyntaxKind.SuperKeyword || receiverType(expr.expression) !== null);
}

/** Name of a function called by its bare name, or null if it is a value passed in at run time. */
function calledFunction(id: ts.Identifier): string | null {
    const found = findLocal(id, id.text);
    if (!found || !found.local) return id.text;
    if (ts.isParameter(found.decl) || ts.isBindingElement(found.decl)) return null;
    // Functions nested directly in a named function are entities called outer.inner
    const outer: string[] = [];
    for (let p: ts.Node | undefined = found.decl.parent; p; p = p.parent) {
        if (ts.isFunctionDeclaration(p) && p.name) outer.unshift(p.name.text);
        else if (ts.isFunctionLike(p) || ts.isClassLike(p)) return null;
    }
    return [...outer, id.text].join('.');
}

function getCalleeName(expr: ts.Expression, sourceFile: ts.SourceFile): string | null {
    if (ts.isIdentifier(expr)) return calledFunction(expr);

    if (expr.kind === ts.SyntaxKind.SuperKeyword) {
        const cls = enclosingClass(expr);
        return cls && baseName(cls);
    }

    if (ts.isPropertyAccessExpression(expr)) {
        const prop = expr.name.text;
        const obj = expr.expression;

        if (obj.kind === ts.SyntaxKind.SuperKeyword) {
            const cls = enclosingClass(expr);
            const base = cls && baseName(cls);
            return base ? `${base}.${prop}` : null;
        }
        const type = receiverType(obj);
        if (type) return `${type}.${prop}`;
        if (obj.kind === ts.SyntaxKind.ThisKeyword) return null;

        if (ts.isIdentifier(obj)) {
            return `${obj.text}.${prop}`;
        }

        // Chained: a.b.c() -> use "b.c" form but just return prop for simplicity
        // This matches the React AST extractor behavior
        if (ts.isPropertyAccessExpression(obj)) {
            const innerProp = obj.name.text;
            return `${innerProp}.${prop}`;
        }

        return prop;
    }

    return null;
}

// ── Type reference extraction ───────────────────────────────────────────

function extractTypeRefs(node: ts.Node, sourceFile: ts.SourceFile): string[] {
    const refs: string[] = [];
    const seen = new Set<string>();

    function walkTypeRefs(n: ts.Node): void {
        if (ts.isTypeReferenceNode(n)) {
            const typeName = n.typeName.getText(sourceFile);
            if (!seen.has(typeName) && !TS_TYPE_BUILTINS.has(typeName)) {
                seen.add(typeName);
                refs.push(typeName);
            }
        }

        // Also catch type annotations in heritage clauses that use generics
        ts.forEachChild(n, walkTypeRefs);
    }

    walkTypeRefs(node);
    return refs;
}

// ── Parameter extraction ────────────────────────────────────────────────

function extractParams(node: ts.SignatureDeclaration | ts.Node): string[] {
    const params: string[] = [];

    if ('parameters' in node && (node as ts.SignatureDeclaration).parameters) {
        const paramList = (node as ts.SignatureDeclaration).parameters;
        for (const param of paramList) {
            collectParamNames(param.name, params);
        }
    }

    return params;
}

function collectParamNames(name: ts.BindingName, params: string[]): void {
    if (ts.isIdentifier(name)) {
        params.push(name.text);
    } else if (ts.isObjectBindingPattern(name)) {
        for (const element of name.elements) {
            collectParamNames(element.name, params);
        }
    } else if (ts.isArrayBindingPattern(name)) {
        for (const element of name.elements) {
            if (ts.isBindingElement(element)) {
                collectParamNames(element.name, params);
            }
        }
    }
}

// ── Decorator extraction ────────────────────────────────────────────────

function extractDecorators(node: ts.Node): string[] {
    const decorators: string[] = [];

    // TypeScript 5.x uses modifiers array that may contain decorators
    if ('modifiers' in node && Array.isArray((node as any).modifiers)) {
        for (const mod of (node as any).modifiers) {
            if (ts.isDecorator(mod)) {
                const expr = mod.expression;
                if (ts.isIdentifier(expr)) {
                    decorators.push(expr.text);
                } else if (ts.isCallExpression(expr)) {
                    if (ts.isIdentifier(expr.expression)) {
                        decorators.push(expr.expression.text);
                    } else if (ts.isPropertyAccessExpression(expr.expression)) {
                        decorators.push(expr.expression.getText());
                    }
                } else if (ts.isPropertyAccessExpression(expr)) {
                    decorators.push(expr.getText());
                }
            }
        }
    }

    return decorators;
}

// ── Inheritance extraction ──────────────────────────────────────────────

function extractInherits(node: ts.ClassDeclaration | ts.ClassExpression | ts.InterfaceDeclaration, sourceFile: ts.SourceFile): string[] {
    const bases: string[] = [];

    if (node.heritageClauses) {
        for (const clause of node.heritageClauses) {
            for (const type of clause.types) {
                const typeName = type.expression.getText(sourceFile);
                // For things like React.Component, extract just "Component"
                const dotIdx = typeName.lastIndexOf('.');
                const name = dotIdx >= 0 ? typeName.substring(dotIdx + 1) : typeName;
                bases.push(name);
            }
        }
    }

    return bases;
}

// ── Import extraction ───────────────────────────────────────────────────

function extractImports(sourceFile: ts.SourceFile): Entity[] {
    const entities: Entity[] = [];

    for (const statement of sourceFile.statements) {
        // ES module imports
        if (ts.isImportDeclaration(statement)) {
            const moduleSpec = statement.moduleSpecifier;
            const moduleName = ts.isStringLiteral(moduleSpec) ? moduleSpec.text : '';
            if (!moduleName) continue;

            const lineStart = getLineNumber(sourceFile, statement.getStart(sourceFile));
            const lineEnd = getLineNumber(sourceFile, statement.getEnd());
            const text = getNodeText(statement, sourceFile);
            const sigHash = sha256Short(`import:${text}`);
            const structHash = sha256Short('other:import');

            const importClause = statement.importClause;
            if (!importClause) {
                // Side-effect import: import 'module'
                entities.push({
                    entity_type: 'import',
                    name: moduleName,
                    line_start: lineStart,
                    line_end: lineEnd,
                    signature_hash: sigHash,
                    structure_hash: structHash,
                    calls: [],
                    inherits: [],
                    type_refs: [],
                    decorators: [],
                    imports: [[moduleName, '*']],
                    params: [],
                });
                continue;
            }

            // Default import: import React from 'react'
            if (importClause.name) {
                const name = importClause.name.text;
                entities.push({
                    entity_type: 'import',
                    name,
                    line_start: lineStart,
                    line_end: lineEnd,
                    signature_hash: sigHash,
                    structure_hash: structHash,
                    calls: [],
                    inherits: [],
                    type_refs: [],
                    decorators: [],
                    imports: [[moduleName, name]],
                    params: [],
                });
            }

            const namedBindings = importClause.namedBindings;
            if (namedBindings) {
                if (ts.isNamespaceImport(namedBindings)) {
                    // import * as fs from 'fs'
                    const name = namedBindings.name.text;
                    entities.push({
                        entity_type: 'import',
                        name,
                        line_start: lineStart,
                        line_end: lineEnd,
                        signature_hash: sigHash,
                        structure_hash: structHash,
                        calls: [],
                        inherits: [],
                        type_refs: [],
                        decorators: [],
                        imports: [[moduleName, '*']],
                        params: [],
                    });
                } else if (ts.isNamedImports(namedBindings)) {
                    // import { foo, bar as baz } from './module'
                    for (const specifier of namedBindings.elements) {
                        const localName = specifier.name.text;
                        const origName = specifier.propertyName
                            ? specifier.propertyName.text
                            : localName;
                        entities.push({
                            entity_type: 'import',
                            name: localName,
                            line_start: lineStart,
                            line_end: lineEnd,
                            signature_hash: sigHash,
                            structure_hash: structHash,
                            calls: [],
                            inherits: [],
                            type_refs: [],
                            decorators: [],
                            imports: [[moduleName, origName]],
                            params: [],
                        });
                    }
                }
            }
        }

        // CommonJS require() calls: const fs = require('fs')
        if (ts.isVariableStatement(statement)) {
            for (const decl of statement.declarationList.declarations) {
                if (!decl.initializer || !ts.isCallExpression(decl.initializer)) continue;
                const callExpr = decl.initializer;
                if (!ts.isIdentifier(callExpr.expression) || callExpr.expression.text !== 'require') continue;
                if (callExpr.arguments.length === 0) continue;
                const arg = callExpr.arguments[0];
                if (!ts.isStringLiteral(arg)) continue;

                const moduleName = arg.text;
                const lineStart = getLineNumber(sourceFile, statement.getStart(sourceFile));
                const lineEnd = getLineNumber(sourceFile, statement.getEnd());
                const text = getNodeText(statement, sourceFile);
                const sigHash = sha256Short(`import:${text}`);
                const structHash = sha256Short('other:import');

                if (ts.isIdentifier(decl.name)) {
                    // const fs = require('fs')
                    const name = decl.name.text;
                    entities.push({
                        entity_type: 'import',
                        name,
                        line_start: lineStart,
                        line_end: lineEnd,
                        signature_hash: sigHash,
                        structure_hash: structHash,
                        calls: [],
                        inherits: [],
                        type_refs: [],
                        decorators: [],
                        imports: [[moduleName, name]],
                        params: [],
                    });
                } else if (ts.isObjectBindingPattern(decl.name)) {
                    // const { a, b } = require('module')
                    for (const element of decl.name.elements) {
                        if (ts.isBindingElement(element) && ts.isIdentifier(element.name)) {
                            const name = element.name.text;
                            entities.push({
                                entity_type: 'import',
                                name,
                                line_start: lineStart,
                                line_end: lineEnd,
                                signature_hash: sigHash,
                                structure_hash: structHash,
                                calls: [],
                                inherits: [],
                                type_refs: [],
                                decorators: [],
                                imports: [[moduleName, name]],
                                params: [],
                            });
                        }
                    }
                }
            }
        }
    }

    return entities;
}

// ── Main AST walker ─────────────────────────────────────────────────────

function walkDeclarations(
    node: ts.Node,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    ts.forEachChild(node, (child) => {
        // Handle export statements — unwrap to the real declaration
        if (ts.isExportAssignment(child)) {
            return;
        }

        if (ts.isExportDeclaration(child)) {
            return;
        }

        // Function declarations
        if (ts.isFunctionDeclaration(child)) {
            extractFunctionDeclaration(child, sourceFile, entities, scope);
            return;
        }

        // Class declarations
        if (ts.isClassDeclaration(child)) {
            extractClassDeclaration(child, sourceFile, entities, scope);
            return;
        }

        // Interface declarations
        if (ts.isInterfaceDeclaration(child)) {
            extractInterfaceDeclaration(child, sourceFile, entities, scope);
            return;
        }

        // Enum declarations
        if (ts.isEnumDeclaration(child)) {
            extractEnumDeclaration(child, sourceFile, entities, scope);
            return;
        }

        // Type alias declarations
        if (ts.isTypeAliasDeclaration(child)) {
            extractTypeAliasDeclaration(child, sourceFile, entities, scope);
            return;
        }

        // Variable statements (const/let/var) — may contain arrow fns, function expressions
        if (ts.isVariableStatement(child)) {
            for (const decl of child.declarationList.declarations) {
                extractVariableDeclarator(child, decl, sourceFile, entities, scope);
            }
            return;
        }

        // Recurse into module blocks, namespaces, etc.
        if (ts.isModuleDeclaration(child)) {
            const modName = child.name.getText(sourceFile);
            if (child.body) {
                walkDeclarations(child.body, sourceFile, entities, [...scope, modName]);
            }
            return;
        }

        // Skip import declarations (handled separately)
        if (ts.isImportDeclaration(child)) {
            return;
        }
    });
}

// ── Function declaration extraction ─────────────────────────────────────

function extractFunctionDeclaration(
    node: ts.FunctionDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = node.name ? node.name.text : 'default';  // export default function () {}

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const calls = node.body ? extractCalls(node.body, sourceFile) : [];
    const typeRefs = extractTypeRefs(node, sourceFile);
    const params = extractParams(node);
    const decorators = extractDecorators(node);

    entities.push({
        entity_type: 'function',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: typeRefs,
        decorators,
        imports: [],
        params,
    });

    // Recurse into body for nested declarations
    if (node.body) {
        walkDeclarations(node.body, sourceFile, entities, [...scope, name]);
    }
}

// ── Variable declarator extraction (arrow fns, fn expressions) ──────────

function extractVariableDeclarator(
    statement: ts.VariableStatement,
    decl: ts.VariableDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    if (!ts.isIdentifier(decl.name)) return;
    const name = decl.name.text;
    if (!decl.initializer) return;

    let value = decl.initializer;

    // Unwrap type assertions: value as Type
    if (ts.isAsExpression(value)) {
        value = value.expression;
    }
    // Unwrap satisfies expressions
    if (ts.isSatisfiesExpression(value)) {
        value = value.expression;
    }
    // Unwrap parenthesized expressions
    if (ts.isParenthesizedExpression(value)) {
        value = value.expression;
    }

    if (ts.isArrowFunction(value) || ts.isFunctionExpression(value)) {
        extractArrowOrFunctionExpression(statement, value, name, sourceFile, entities, scope);
    } else if (ts.isCallExpression(value)) {
        // Check if it wraps a function (e.g., memo(() => ...), forwardRef(...))
        extractCallWrapper(statement, value, name, sourceFile, entities, scope);
    }
    // Other file-level values: `export const handlers = { save() {...} }`, `const app = createApp()`
    const added = entities[entities.length - 1]?.name === scopedName(name, scope);
    if (added || !ts.isSourceFile(statement.parent)) return;
    const calls = extractCalls(decl.initializer, sourceFile);
    if (calls.length === 0 || calls.includes('require')) return;
    entities.push(blockEntity('variable', scopedName(name, scope), statement, calls, sourceFile));
}

function blockEntity(
    type: Entity['entity_type'], name: string, node: ts.Node, calls: string[], sourceFile: ts.SourceFile,
): Entity {
    const text = getNodeText(node, sourceFile);
    return {
        entity_type: type,
        name,
        line_start: getLineNumber(sourceFile, node.getStart(sourceFile)),
        line_end: getLineNumber(sourceFile, node.getEnd()),
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: [],
        decorators: [],
        imports: [],
        params: [],
    };
}

/** Names a module passes on: `export { a } from './b'`, `export * from './b'`, `export default a`. */
function extractReExports(sourceFile: ts.SourceFile): Entity[] {
    const found: Entity[] = [];
    const add = (node: ts.Node, name: string, module: string, original: string, params: string[] = []) => {
        found.push({ ...blockEntity('import', name, node, [], sourceFile), imports: [[module, original]], params });
    };
    for (const s of sourceFile.statements) {
        if (ts.isExportAssignment(s) && ts.isIdentifier(s.expression)) add(s, 'default', '', s.expression.text);
        if (!ts.isExportDeclaration(s)) continue;
        const module = s.moduleSpecifier && ts.isStringLiteral(s.moduleSpecifier) ? s.moduleSpecifier.text : '';
        if (!s.exportClause) {
            add(s, `* from ${module}`, module, '*', ['export *']);
        } else if (ts.isNamespaceExport(s.exportClause)) {
            add(s, s.exportClause.name.text, module, '*');
        } else {
            for (const e of s.exportClause.elements) {
                const original = (e.propertyName ?? e.name).text;
                if (module || original !== e.name.text) add(s, e.name.text, module, original);
            }
        }
    }
    return found;
}

/** Calls made by loose statements such as `main()` at the bottom of a script. */
function extractModuleCode(sourceFile: ts.SourceFile): Entity[] {
    const loose = sourceFile.statements.filter((s) => ts.isExpressionStatement(s) || ts.isExportAssignment(s) ||
        ts.isIfStatement(s) || ts.isTryStatement(s) || ts.isBlock(s) || ts.isIterationStatement(s, false));
    const calls = [...new Set(loose.flatMap((s) => extractCalls(s, sourceFile)))];
    return calls.length ? [blockEntity('module_code', '__module__', loose[0], calls, sourceFile)] : [];
}

function extractArrowOrFunctionExpression(
    statement: ts.VariableStatement,
    fn: ts.ArrowFunction | ts.FunctionExpression,
    name: string,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, statement.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, statement.getEnd());
    const text = getNodeText(statement, sourceFile);

    const bodyNode = fn.body;
    const calls = extractCalls(bodyNode, sourceFile);
    const typeRefs = extractTypeRefs(statement, sourceFile);
    const params = extractParams(fn);
    const decorators = extractDecorators(statement);

    entities.push({
        entity_type: 'function',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: typeRefs,
        decorators,
        imports: [],
        params,
    });
}

function extractCallWrapper(
    statement: ts.VariableStatement,
    callExpr: ts.CallExpression,
    name: string,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    // Skip require() calls (handled in import extraction)
    const calleeName = getCalleeName(callExpr.expression, sourceFile);
    if (calleeName === 'require') return;

    // Check if the call wraps a function argument
    let hasFnArg = false;
    for (const arg of callExpr.arguments) {
        if (ts.isArrowFunction(arg) || ts.isFunctionExpression(arg)) {
            hasFnArg = true;
            break;
        }
    }

    if (!hasFnArg) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, statement.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, statement.getEnd());
    const text = getNodeText(statement, sourceFile);

    const calls = extractCalls(callExpr, sourceFile);
    const typeRefs = extractTypeRefs(statement, sourceFile);
    const decorators = extractDecorators(statement);

    // Extract params from the inner function argument
    let params: string[] = [];
    for (const arg of callExpr.arguments) {
        if (ts.isArrowFunction(arg) || ts.isFunctionExpression(arg)) {
            params = extractParams(arg);
            break;
        }
    }

    entities.push({
        entity_type: 'function',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: typeRefs,
        decorators,
        imports: [],
        params,
    });
}

// ── Class declaration extraction ────────────────────────────────────────

function extractClassDeclaration(
    node: ts.ClassDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = node.name ? node.name.text : '';
    if (!name) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const inherits = extractInherits(node, sourceFile);
    // Methods and the constructor are entities of their own and carry their own calls
    const calls = [...new Set(node.members
        .filter((m) => ts.isPropertyDeclaration(m) || ts.isClassStaticBlockDeclaration(m))
        .flatMap((m) => extractCalls(m, sourceFile)))];
    const typeRefs = extractTypeRefs(node, sourceFile);
    const decorators = extractDecorators(node);

    entities.push({
        entity_type: 'class',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits,
        type_refs: typeRefs,
        decorators,
        imports: [],
        params: [],
    });

    // Extract methods, getters, setters
    for (const member of node.members) {
        if (ts.isMethodDeclaration(member) || ts.isGetAccessorDeclaration(member) || ts.isSetAccessorDeclaration(member)) {
            extractMethodDeclaration(member, sourceFile, entities, [...scope, name]);
        }
        if (ts.isConstructorDeclaration(member)) {
            extractConstructor(member, name, sourceFile, entities, scope);
        }
    }
}

function extractMethodDeclaration(
    node: ts.MethodDeclaration | ts.GetAccessorDeclaration | ts.SetAccessorDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const nameNode = node.name;
    if (!nameNode) return;
    const name = nameNode.getText(sourceFile);
    if (!name) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const calls = node.body ? extractCalls(node.body, sourceFile) : [];
    const typeRefs = extractTypeRefs(node, sourceFile);
    const params = extractParams(node);
    const decorators = extractDecorators(node);

    entities.push({
        entity_type: 'function',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: typeRefs,
        decorators,
        imports: [],
        params,
    });
}

function extractConstructor(
    node: ts.ConstructorDeclaration,
    className: string,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = 'constructor';
    const scoped = scopedName(name, [...scope, className]);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const calls = node.body ? extractCalls(node.body, sourceFile) : [];
    const typeRefs = extractTypeRefs(node, sourceFile);
    const params = extractParams(node);

    entities.push({
        entity_type: 'function',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls,
        inherits: [],
        type_refs: typeRefs,
        decorators: [],
        imports: [],
        params,
    });
}

// ── Interface declaration extraction ────────────────────────────────────

function extractInterfaceDeclaration(
    node: ts.InterfaceDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = node.name.text;
    if (!name) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const inherits = extractInherits(node, sourceFile);
    const typeRefs = extractTypeRefs(node, sourceFile);

    entities.push({
        entity_type: 'class',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls: [],
        inherits,
        type_refs: typeRefs,
        decorators: [],
        imports: [],
        params: [],
    });
}

// ── Enum declaration extraction ─────────────────────────────────────────

function extractEnumDeclaration(
    node: ts.EnumDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = node.name.text;
    if (!name) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    entities.push({
        entity_type: 'class',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls: [],
        inherits: [],
        type_refs: [],
        decorators: [],
        imports: [],
        params: [],
    });
}

// ── Type alias declaration extraction ───────────────────────────────────

function extractTypeAliasDeclaration(
    node: ts.TypeAliasDeclaration,
    sourceFile: ts.SourceFile,
    entities: Entity[],
    scope: string[],
): void {
    const name = node.name.text;
    if (!name) return;

    const scoped = scopedName(name, scope);
    const lineStart = getLineNumber(sourceFile, node.getStart(sourceFile));
    const lineEnd = getLineNumber(sourceFile, node.getEnd());
    const text = getNodeText(node, sourceFile);

    const typeRefs = extractTypeRefs(node, sourceFile);

    entities.push({
        entity_type: 'variable',
        name: scoped,
        line_start: lineStart,
        line_end: lineEnd,
        signature_hash: sha256Short(text),
        structure_hash: sha256Short(text.replace(name, '___')),
        calls: [],
        inherits: [],
        type_refs: typeRefs,
        decorators: [],
        imports: [],
        params: [],
    });
}

// ── Public API ──────────────────────────────────────────────────────────

/**
 * Parse TypeScript/JavaScript source code and extract code entities.
 *
 * @param source  The full source text (UTF-8 string).
 * @param filePath  The file path, used to determine script kind (.ts/.tsx/.js/.jsx).
 * @returns  Array of extracted entities.
 */
export function parseTypeScript(source: string, filePath: string): Entity[] {
    if (!source || !source.trim()) {
        return [];
    }

    try {
        const scriptKind = getScriptKind(filePath);
        const sourceFile = ts.createSourceFile(
            filePath || 'unnamed.ts',
            source,
            ts.ScriptTarget.Latest,
            /* setParentNodes */ true,
            scriptKind,
        );

        const entities: Entity[] = [];

        // Pass 1: Extract imports
        const importEntities = extractImports(sourceFile);
        entities.push(...importEntities);

        // Pass 2: Extract declarations
        walkDeclarations(sourceFile, sourceFile, entities, []);
        entities.push(...extractReExports(sourceFile), ...extractModuleCode(sourceFile));

        return entities;
    } catch (err) {
        // Let errors propagate so the server returns { ok: false, error: ... }
        // This allows the Python side to distinguish "no entities" from "parse failed"
        // and fall back to the regex extractor
        throw err;
    }
}
