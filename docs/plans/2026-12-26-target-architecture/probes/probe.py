import sys
sys.dont_write_bytecode = True
from streamrag.bridge._original import DeltaGraphBridge, _generate_node_id
from streamrag.models import CodeChange, GraphNode

def edges(b):
    out=[]
    for src, lst in b.graph._outgoing_edges.items():
        for e in lst:
            s=b.graph.get_node(e.source_id); t=b.graph.get_node(e.target_id)
            if s and t: out.append((s.file_path, s.name, e.edge_type, t.file_path, t.name, e.properties.get("confidence")))
    return sorted(out, key=str)

def inc(files):
    b=DeltaGraphBridge()
    for p,c in files.items():
        b.process_change(CodeChange(file_path=p, old_content="", new_content=c))
    return b
def bulk(files):
    b=DeltaGraphBridge()
    for p in files: b.note_local_package(p)
    b._bulk_loading=True
    for p,c in files.items():
        b.process_change(CodeChange(file_path=p, old_content="", new_content=c))
    b.resolve_all_edges()
    return b
def show(title, b):
    print("==", title)
    for e in edges(b): print("  ", e)
    print("   stats", b._resolution_stats, "ambiguous", len(b._ambiguous_edges))

# 1. Python builtin-named project function
f={"pkg/a.py":"def format(x):\n    return x\n\ndef compile(x):\n    return x\n\ndef use():\n    format(1)\n    compile(2)\n"}
show("1 builtin-named local functions (incremental)", inc(f)); show("1 bulk", bulk(f))

# 2. third-party package not in known list -> import linked to unrelated project def
f={"pkg/a.py":"from somepkg.tools import parse\n\ndef use():\n    parse(1)\n", "other/z.py":"def parse(x):\n    return x\n"}
show("2 unknown third-party import (incremental)", inc(f)); show("2 bulk", bulk(f))

# 3. star import: bulk vs incremental
f={"pkg/b.py":"def helper():\n    pass\n", "pkg/a.py":"from pkg.b import *\n\ndef use():\n    helper()\n"}
show("3 star import incremental", inc(f)); show("3 star import bulk", bulk(f))

# 4. cross-language exact name
b=DeltaGraphBridge()
b.process_change(CodeChange(file_path="app/a.py", old_content="", new_content="def use():\n    render_page()\n"))
b.graph.add_node(GraphNode(id=_generate_node_id("native/x.rs","function","render_page"), type="function", name="render_page", file_path="native/x.rs", line_start=1, line_end=2, properties={}))
src=b.graph.get_node(_generate_node_id("app/a.py","function","use"))
n=b._link_references(src, ("calls",)); show("4 python caller -> rust-only definition", b)

# 5. JS dotted name through package import guesses a method
b=DeltaGraphBridge()
def add(fp,t,name,**props):
    nd=GraphNode(id=_generate_node_id(fp,t,name), type=t, name=name, file_path=fp, line_start=1, line_end=2, properties=props); b.graph.add_node(nd); return nd
add("web/a.ts","import","api", imports=[["some-sdk","api"]])
caller=add("web/a.ts","function","load", calls=["api.loadUsers"])
add("web/store.ts","class","Store"); add("web/store.ts","function","Store.loadUsers")
b._link_references(caller, ("calls",)); show("5 JS pkg-import receiver, dotted call", b)

# 6. delete target -> callers silently retargeted; rename
f={"pkg/a.py":"def foo():\n    pass\n", "pkg/c.py":"from pkg.a import foo\n\ndef use():\n    foo()\n", "zzz/other.py":"def foo():\n    pass\n"}
b=inc(f); show("6 before delete", b)
ops=b.process_change(CodeChange(file_path="pkg/a.py", old_content=f["pkg/a.py"], new_content="def bar():\n    pass\n"))
print("   ops", [(o.op_type, o.properties) for o in ops]); show("6 after foo->bar in pkg/a.py", b)

# 7. stats after bulk
f={"pkg/a.py":"def a():\n    b()\n\ndef b():\n    pass\n"}
show("7 bulk stats", bulk(f)); show("7 inc stats", inc(f))

# 8. module index collision after removing one file
b=inc({"x/util.py":"def u():\n    pass\n", "y/util.py":"def u():\n    pass\n"})
print("== 8 collisions", sorted(b._module_file_collisions), b._get_module_file("util"))
b.remove_file("y/util.py"); print("   after removing y/util.py:", sorted(b._module_file_collisions), b._get_module_file("util"), b._module_file_index.get("util"))
b=inc({"x/util.py":"def u():\n    pass\n", "y/util.py":"def u():\n    pass\n"})
b.remove_file("x/util.py"); print("   after removing x/util.py (owner):", sorted(b._module_file_collisions), b._get_module_file("util"), b._module_file_index.get("util"), b._get_module_file("y.util"))
