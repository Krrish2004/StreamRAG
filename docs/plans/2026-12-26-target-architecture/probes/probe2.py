import sys
sys.dont_write_bytecode = True
exec(open('docs/plans/2026-12-26-target-architecture/probes/probe.py').read().split("# 1. Python builtin")[0])
f={"pkg/b.py":"def helper():\n    pass\n","pkg/a.py":"from pkg.b import helper\n\ndef helper():\n    pass\n\ndef use():\n    helper()\n"}
b=bulk(f); show("9 shadowed import, fresh bulk", b)
b._semantic_paths.clear(); b.resolve_all_edges(); show("9 same graph relinked without semantic paths (as after restore)", b)
from streamrag.extractor import extract
print([ (e.name, e.calls) for e in extract("def format(x):\n    return x\n\ndef use():\n    format(1)\n    foo()\n")])
