/** Work out which class a receiver such as `this.router` or `node` belongs to, from syntax alone. */

import * as ts from "typescript";

type ClassNode = ts.ClassDeclaration | ts.ClassExpression;

/** The class whose `this` applies at a node, if any. */
export function enclosingClass(node: ts.Node): ClassNode | null {
    for (let p: ts.Node | undefined = node.parent; p; p = p.parent) {
        if (ts.isClassDeclaration(p) || ts.isClassExpression(p)) return p;
        // Plain functions have their own `this`; arrows and methods keep the class's.
        if (ts.isFunctionDeclaration(p) || ts.isFunctionExpression(p)) return null;
    }
    return null;
}

/** Name of the class a class extends. */
export function baseName(cls: ClassNode): string | null {
    const clause = cls.heritageClauses?.find((c) => c.token === ts.SyntaxKind.ExtendsKeyword);
    const base = clause?.types[0]?.expression;
    return base && ts.isIdentifier(base) ? base.text : null;
}

/** Class named by a type annotation; `Foo | undefined` counts as Foo. */
function typeName(type: ts.TypeNode | undefined): string | null {
    if (!type) return null;
    if (ts.isUnionTypeNode(type)) {
        const named = type.types.filter(ts.isTypeReferenceNode);
        return named.length === 1 ? typeName(named[0]) : null;
    }
    return ts.isTypeReferenceNode(type) && ts.isIdentifier(type.typeName) ? type.typeName.text : null;
}

function declaredType(decl: { type?: ts.TypeNode; initializer?: ts.Expression }): string | null {
    const annotated = typeName(decl.type);
    if (annotated) return annotated;
    const value = decl.initializer;
    if (value && ts.isNewExpression(value) && ts.isIdentifier(value.expression)) return value.expression.text;
    if (value && ts.isAsExpression(value)) return typeName(value.type);
    return null;
}

type Local = ts.ParameterDeclaration | ts.VariableDeclaration | ts.FunctionDeclaration | ts.BindingElement;

function bound(name: ts.BindingName, decl: Local, wanted: string): Local | null {
    if (ts.isIdentifier(name)) return name.text === wanted ? decl : null;
    for (const element of name.elements) {
        if (ts.isOmittedExpression(element)) continue;
        const found = bound(element.name, element, wanted);
        if (found) return found;
    }
    return null;
}

function inStatements(statements: readonly ts.Statement[], name: string): Local | null {
    for (const s of statements) {
        if (ts.isFunctionDeclaration(s) && s.name?.text === name) return s;
        if (!ts.isVariableStatement(s)) continue;
        for (const d of s.declarationList.declarations) {
            const found = bound(d.name, d, name);
            if (found) return found;
        }
    }
    return null;
}

/** The parameter or variable a name refers to. `local` is false for file-level ones. */
export function findLocal(node: ts.Node, name: string): { decl: Local; local: boolean } | null {
    for (let p: ts.Node | undefined = node.parent; p; p = p.parent) {
        let found: Local | null = null;
        if (ts.isBlock(p) || ts.isSourceFile(p) || ts.isModuleBlock(p) || ts.isCaseClause(p)) {
            found = inStatements(p.statements, name);
        } else if (ts.isFunctionLike(p)) {
            for (const param of p.parameters) found = found || bound(param.name, param, name);
        } else if ((ts.isForStatement(p) || ts.isForOfStatement(p) || ts.isForInStatement(p))
            && p.initializer && ts.isVariableDeclarationList(p.initializer)) {
            for (const d of p.initializer.declarations) found = found || bound(d.name, d, name);
        }
        if (found) return { decl: found, local: !ts.isSourceFile(p) && !ts.isModuleBlock(p) };
    }
    return null;
}

/** Class of a class's property, from its declaration or a constructor parameter property. */
function propertyType(cls: ClassNode, name: string): string | null {
    for (const m of cls.members) {
        if (ts.isPropertyDeclaration(m) && m.name.getText() === name) return declaredType(m);
        if (ts.isGetAccessorDeclaration(m) && m.name.getText() === name) return typeName(m.type);
        if (ts.isConstructorDeclaration(m)) {
            const p = m.parameters.find((x) => x.modifiers?.length && x.name.getText() === name);
            if (p) return declaredType(p);
        }
    }
    return null;
}

/** Class of a receiver expression, or null when the syntax does not say. */
export function receiverType(expr: ts.Expression): string | null {
    if (ts.isParenthesizedExpression(expr) || ts.isNonNullExpression(expr)) return receiverType(expr.expression);
    if (ts.isNewExpression(expr) && ts.isIdentifier(expr.expression)) return expr.expression.text;
    if (ts.isAsExpression(expr)) return typeName(expr.type);
    if (expr.kind === ts.SyntaxKind.ThisKeyword) return enclosingClass(expr)?.name?.text ?? null;
    if (ts.isIdentifier(expr)) {
        const decl = findLocal(expr, expr.text)?.decl;
        return decl && !ts.isFunctionDeclaration(decl) && !ts.isBindingElement(decl) ? declaredType(decl) : null;
    }
    if (ts.isPropertyAccessExpression(expr) && expr.expression.kind === ts.SyntaxKind.ThisKeyword) {
        const cls = enclosingClass(expr);
        return cls && propertyType(cls, expr.name.text);
    }
    return null;
}
