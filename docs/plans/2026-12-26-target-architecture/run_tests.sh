#!/usr/bin/env bash
# The whole test suite in parts that run at the same time. Exits non-zero if any part fails.
cd "$(git rev-parse --show-toplevel)" || exit 1
T=".venv/bin/python -m pytest -q -p no:cacheprovider"
out=$(mktemp -d); pids=()
part() { local name=$1; shift; { $T "$@" >"$out/$name" 2>&1; code=$?; [ $code -eq 5 ] && code=0; exit $code; } & pids+=($!); }
part a-g $(ls tests/test_[a-g]*.py | grep -v 'embedding\|end_to_end')
part h-z tests/test_[h-z]*.py
part folders $(find tests -mindepth 1 -maxdepth 1 -type d ! -name __pycache__)
part slow $(ls tests/test_end_to_end.py tests/test_embedding*.py 2>/dev/null)
status=0; for p in "${pids[@]}"; do wait "$p" || status=1; done
grep -hE '^(FAILED|ERROR|E  )|passed|failed|skipped' "$out"/*; rm -r "$out"; exit $status
