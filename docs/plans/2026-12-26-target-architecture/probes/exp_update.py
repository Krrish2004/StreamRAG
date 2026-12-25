import sys
sys.path.insert(0, ".")  # Run from the top of the repository
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
def names(b, f=None):
    return sorted((n.file_path, n.type, n.name) for n in b.graph.get_all_nodes() if f is None or n.file_path == f)
def ch(b, f, old, new):
    return b.process_change(CodeChange(file_path=f, old_content=old, new_content=new))

print("== 1 broken then fixed with deletion")
b = DeltaGraphBridge()
v1 = "def f():\n    return 1\n\ndef g():\n    return 2\n"
v2 = "def f(:\n    return 1\n"
v3 = "def f():\n    return 1\n"
ch(b, "a.py", "", v1); print(names(b))
ops = ch(b, "a.py", b._file_contents.get("a.py", ""), v2); print("broken ops", ops, names(b), repr(b._file_contents["a.py"][:10]))
ops = ch(b, "a.py", b._file_contents.get("a.py", ""), v3); print("fixed ops", [(o.op_type, o.properties.get("name")) for o in ops], names(b))

print("== 2 comment-only file after having entities")
b = DeltaGraphBridge()
ch(b, "a.py", "", v1)
ops = ch(b, "a.py", v1, "# nothing here any more\n"); print(ops, names(b))
ops = ch(b, "a.py", v1, '"""doc only"""\n'); print(ops, names(b))
ops = ch(b, "a.py", v1, ''); print(len(ops), names(b))

print("== 3 never parsed")
b = DeltaGraphBridge()
print(ch(b, "a.py", "", "def f(:\n  pass\ndef ok():\n    pass\n"), names(b))

print("== 4 add_node op properties")
b = DeltaGraphBridge()
ops = ch(b, "a.py", "", "def f():\n    return g()\n\ndef g():\n    return 2\n\nclass K:\n    pass\n")
for o in ops: print(o.op_type, o.node_type, o.properties.get("name"), o.properties.get("calls"), sorted(o.properties)[:3])

print("== 5 reverse import sweep")
b = DeltaGraphBridge()
ch(b, "pkg/b.py", "", "def foo():\n    return 1\n")
ch(b, "pkg/c.py", "", "from pkg.b import foo\n\ndef use():\n    return foo()\n")
def imp_edges(b):
    out = []
    for n in b.graph.get_all_nodes():
        if n.type == "import":
            for e in b.graph.get_outgoing_edges(n.id):
                t = b.graph.get_node(e.target_id); out.append((n.file_path, n.name, e.edge_type, t.file_path, t.name))
    return sorted(out)
print("before", imp_edges(b))
ch(b, "other/a.py", "", "def foo():\n    return 3\n")
print("incremental", imp_edges(b))
b.resolve_all_edges()
print("after resolve_all", imp_edges(b))

print("== 6 rename vs delete")
b = DeltaGraphBridge()
ch(b, "m.py", "", "def old_name(x):\n    return x + 1\n")
ch(b, "u.py", "", "from m import old_name\n\ndef use():\n    return old_name(1)\n")
ops = ch(b, "m.py", "def old_name(x):\n    return x + 1\n", "def new_name(x):\n    return x + 1\n")
print([(o.op_type, o.properties) for o in ops])
b = DeltaGraphBridge()
ch(b, "m.py", "", "def old_name(x):\n    return x + 1\n")
ch(b, "u.py", "", "from m import old_name\n\ndef use():\n    return old_name(1)\n")
ops = ch(b, "m.py", "def old_name(x):\n    return x + 1\n", "def other(y):\n    return y + 2\n")
print("replace-by-similar:", [(o.op_type, o.properties) for o in ops])

print("== 7 module index after remove")
b = DeltaGraphBridge()
ch(b, "x/util.py", "", "def a():\n    pass\n")
ch(b, "y/util.py", "", "def b():\n    pass\n")
print(b._module_file_index.get("util"), sorted(b._module_file_collisions))
b.remove_file("y/util.py"); print("removed loser:", b._module_file_index.get("util"), sorted(b._module_file_collisions), b._get_module_file("util"))
b = DeltaGraphBridge()
ch(b, "x/util.py", "", "def a():\n    pass\n")
ch(b, "y/util.py", "", "def b():\n    pass\n")
b.remove_file("x/util.py"); print("removed winner:", b._module_file_index.get("util"), b._module_file_index.get("y.util"), sorted(b._module_file_collisions))

print("== 8 duplicate names")
b = DeltaGraphBridge()
ops = ch(b, "d.py", "", "import os\nif os.name == 'nt':\n    def f():\n        return 1\nelse:\n    def f():\n        return 2\n")
print(names(b))
print("== 9 remove_file had_callers")
b = DeltaGraphBridge()
ch(b, "m.py", "", "def old_name(x):\n    return x + 1\n")
ch(b, "u.py", "", "from m import old_name\n\ndef use():\n    return old_name(1)\n")
print([(o.op_type, o.properties) for o in b.remove_file("m.py")])
print("oplog", b._op_log, b._last_batch)
