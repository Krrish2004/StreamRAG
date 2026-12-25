"""Every in-project call in a Python package, resolved by jedi.

Usage: truth_python.py <package dir> <out.json>
Writes {"files": [...], "calls": [[file, name, caller file, caller], ...]}.
"""

import ast
import json
import os
import sys
from typing import List, Tuple

import jedi

Scope = Tuple[int, int, str]


def scopes(tree: ast.AST) -> List[Scope]:
    """(first line, last line, dotted name) of every function and class."""
    found: List[Scope] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                found.append((child.lineno, child.end_lineno, name))
                visit(child, name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def enclosing(all_scopes: List[Scope], line: int) -> str:
    inside = [s for s in all_scopes if s[0] <= line <= s[1]]
    return max(inside)[2] if inside else "<module>"


def main(root: str, out: str) -> None:
    root = os.path.realpath(root)
    files = sorted(os.path.relpath(os.path.join(d, f), root)
                   for d, _, names in os.walk(root) for f in names if f.endswith(".py"))
    sources = {f: open(os.path.join(root, f), encoding="utf-8").read() for f in files}
    trees = {f: ast.parse(s) for f, s in sources.items()}
    where = {f: scopes(t) for f, t in trees.items()}
    names = {(f, first): name for f, ss in where.items() for first, _, name in ss}
    calls, project = set(), jedi.Project(root)
    for file in files:
        script = jedi.Script(sources[file], path=os.path.join(root, file), project=project)
        for node in ast.walk(trees[file]):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                line, column = node.func.lineno, node.func.col_offset
            elif isinstance(node.func, ast.Attribute):
                line, column = node.func.end_lineno, node.func.end_col_offset - 1
            else:
                continue
            try:
                targets = script.goto(line, column, follow_imports=True)
            except Exception:  # jedi fails on a few expressions; they are left out for everyone
                continue
            for t in targets:
                key = (os.path.relpath(str(t.module_path), root), t.line) if t.module_path else None
                if t.type in ("function", "class") and key in names:
                    calls.add((key[0], names[key], file, enclosing(where[file], node.lineno)))
    with open(out, "w") as f:
        json.dump({"files": files, "calls": sorted(calls)}, f)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
