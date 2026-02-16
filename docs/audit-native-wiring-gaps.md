# Native AST Parser Full Bug Audit

**Date:** 2026-02-16
**Branch:** v2
**Audited by:** 5 parallel subagents (registry, daemon, regex, protocol, tests)
**Test suite:** 895 tests passing

---

## Executive Summary

Full codebase audit found **16 bugs** across 5 areas. **3 are High severity**, **7 Medium**, **3 Low**, **3 Info**. The most critical is a partial-ImportError bug in `create_default_registry()` that can silently overwrite working native extractors with regex fallbacks.

| Area | Bugs Found |
|------|-----------|
| Registry & Extractor Wiring | 4 bugs (1 High, 2 Medium, 1 Low) |
| Daemon Lifecycle | 5 bugs (1 High, 3 Medium, 1 Low) |
| Protocol & Socket Communication | 4 bugs (1 High, 2 Medium, 1 Low) |
| Regex Direct Usage | 0 bugs |
| Test Suite | 7 bugs (0 High, 4 Medium, 3 Low) |

---

## Registry & Extractor Wiring Bugs

### BUG R1: Partial ImportError in `create_default_registry()` overwrites working native extractors
- **Severity**: High
- **File**: `streamrag/languages/registry.py:205-228`
- **Description**: All seven `_create_native_*_extractor()` calls are in a single `try` block. If any call after the first raises `ImportError` (e.g., `_create_native_java_extractor()` fails), the `except` block registers ALL fallback extractors from scratch. Because `ExtractorRegistry.register()` overwrites the extension cache (`self._extension_cache[ext] = extractor`), the fallback extractors replace already-registered working native extractors.
- **Impact**: One language's import failure silently degrades ALL languages to regex fallback. The `_extractors` list has duplicates, and the extension cache (fast path) points to regex extractors.
- **Fix**: Register each native extractor in its own `try/except ImportError`:
  ```python
  _NATIVE_FACTORIES = [
      (_create_native_react_extractor, _create_react_extractor),
      (_create_native_typescript_extractor, lambda: TypeScriptExtractor()),
      # ...
  ]
  for native_fn, fallback_fn in _NATIVE_FACTORIES:
      try:
          registry.register(native_fn())
      except ImportError:
          registry.register(fallback_fn())
  ```

### BUG R2: `.h` extension mismatch between registry (C++) and Rust daemon (C)
- **Severity**: Medium
- **File**: `streamrag/languages/registry.py:158` and `parsers/rust/src/main.rs:209`
- **Description**: Registry's C++ NativeExtractor claims `.h` files, routes them to `rust.sock`. But the Rust daemon dispatches `.h` to `c_parser::parse_c`, not `cpp_parser::parse_cpp`. The C++ match arm (`"cpp" | "cc" | "cxx" | "hpp" | "hh" | "hxx"`) does not include `"h"`.
- **Impact**: `.h` files with C++ constructs (classes, templates, namespaces) are parsed as plain C, missing those entities. Fallback is NOT triggered because the daemon returns `{ok: true}` with partial (C-only) results.
- **Fix**: Move `"h"` from C match arm to C++ match arm in `parsers/rust/src/main.rs`.

### BUG R3: Java daemon `packEntity()` skips unhandled types, corrupting msgpack stream
- **Severity**: Medium
- **File**: `parsers/java/src/main/java/streamrag/Server.java:258-281`
- **Description**: `packEntity()` declares a map header with `entity.size()` entries, then only handles `String`, `Integer`, and `List` values. Any other type (`Long`, `Boolean`, `null`, `Map`) silently skips the value while the key is packed, producing fewer values than the declared map size.
- **Impact**: Not triggered by current `Parser.java` output, but any future field addition with a non-String/Integer/List type silently corrupts the msgpack stream.
- **Fix**: Add handlers for `Boolean`, `null`, `Long`, `Double`, or add a catch-all `packNil()`.

### BUG R4: Java `getStr()` crashes on non-string msgpack keys
- **Severity**: Low
- **File**: `parsers/java/src/main/java/streamrag/Server.java:192`
- **Description**: Calls `entry.getKey().asStringValue()` without checking `isStringValue()` first. Throws `MessageTypeCastException` if a key is binary-encoded. The companion `getStringOrBin()` handles this correctly.
- **Impact**: Not triggered with current Python client (`use_bin_type=True`), but crashes on non-standard clients.
- **Fix**: Add `entry.getKey().isStringValue()` guard.

---

## Daemon Lifecycle Bugs

### BUG D1: `handle_shutdown` RPC calls `loop.stop()` which aborts cleanup
- **Severity**: High
- **File**: `streamrag/daemon.py:290`
- **Description**: `handle_shutdown` calls both `server.close()` and `loop.call_soon(loop.stop)`. The `loop.stop()` fires during `_cleanup`'s `await` points, halting the event loop prematurely. Under `asyncio.run()`, this can raise `RuntimeError("Event loop stopped before Future completed.")`.
- **Impact**: RPC-triggered shutdown can exit without cleaning up parser daemons, socket files, or PID files. Stale files prevent next daemon startup. Parser subprocesses become orphaned.
- **Fix**: Remove `loop.call_soon(loop.stop)`. `server.close()` alone causes `serve_forever()` to return, triggering the `finally: await _cleanup()` block.

### BUG D2: `handle_shutdown` RPC does not stop parser daemons
- **Severity**: Medium
- **File**: `streamrag/daemon.py:283-293`
- **Description**: Unlike signal-based `_shutdown()` (line 868-873) which calls `self._parser_manager.stop_all()`, the RPC `handle_shutdown` does not. Combined with BUG D1 (which can abort `_cleanup`), parser daemons are never stopped.
- **Impact**: Parser daemon subprocesses (TypeScript/Rust/Java) become orphaned when shutdown is triggered via RPC.
- **Fix**: Add `self._parser_manager.stop_all()` to `handle_shutdown`.

### BUG D3: `start()` spins for 10s when child process crashes immediately
- **Severity**: Medium
- **File**: `streamrag/parsers/manager.py:95-98`
- **Description**: Socket wait loop polls for 10 seconds but never calls `proc.poll()` to detect early process death. Since `start()` runs synchronously for 3 languages, blocks the event loop for up to 30 seconds.
- **Impact**: Daemon startup delayed by 30 seconds when parser binaries are unavailable.
- **Fix**: Add `if proc.poll() is not None: break` inside the wait loop.

### BUG D4: `shutdown_executor()` permanently destroys thread pool with no recovery
- **Severity**: Medium
- **File**: `streamrag/parsers/wrapper.py:31-33`
- **Description**: Module-level `ThreadPoolExecutor` is shut down permanently. In-process daemon restarts (tests, process supervisors) cause `RuntimeError: cannot schedule new futures after shutdown` on all `_run_async()` calls.
- **Impact**: Native parsing silently degrades to regex fallback after any in-process restart.
- **Fix**: Use lazy executor creation that recreates after shutdown.

### BUG D5: `ensure_running()` doesn't track externally-started daemons for cleanup
- **Severity**: Low
- **File**: `streamrag/parsers/manager.py:151-169`
- **Description**: When `ensure_running()` finds an existing daemon via socket ping, it returns `True` without adding to `self._processes`. `stop_all()` only iterates `_processes`, so these daemons are never stopped.
- **Impact**: Parser daemons from previous runs survive across StreamRAG daemon restarts and accumulate.
- **Fix**: Have `stop_all()` attempt `stop()` on all known language names, not just `_processes` keys.

---

## Protocol & Socket Communication Bugs

### BUG P1: Java daemon shutdown never unblocks the main accept loop
- **Severity**: High
- **File**: `parsers/java/src/main/java/streamrag/Server.java:134-135`
- **Description**: Handler thread sets `running = false` but the main thread is blocked in `server.accept()` (blocking mode). Nothing closes the `ServerSocketChannel` to unblock it. Compare: TypeScript calls `server.close()` + `process.exit(0)`, Rust uses `Notify` with `tokio::select!`.
- **Impact**: Java daemon never exits cleanly via "shutdown" socket action. Manager falls through to `proc.terminate()`, but cleanup code may not run properly.
- **Fix**: Store `ServerSocketChannel` in a field and call `server.close()` when shutdown is received.

### BUG P2: Java `structureHash` replaces ALL occurrences of entity name
- **Severity**: Medium
- **File**: `parsers/java/src/main/java/streamrag/Parser.java:541`
- **Description**: Java's `String.replace(name, "___")` replaces ALL occurrences. Python uses `replace(name, "___", 1)`, Rust uses `replacen(name, "___", 1)`, JS `replace()` with string replaces only first. Produces different `structure_hash` when entity name appears multiple times in source.
- **Impact**: Structure hash mismatch between Java daemon and all other extractors. Breaks rename detection for Java files when transitioning between native and fallback parsing.
- **Fix**: Change to `text.replaceFirst(Pattern.quote(name), "___")`.

### BUG P3: TypeScript daemon exits before flushing shutdown response
- **Severity**: Medium
- **File**: `parsers/typescript/src/server.ts:95-101`
- **Description**: After `socket.write()` (async/buffered), calls `process.exit(0)` which terminates before response is flushed. Python client may see connection reset instead of `{ok: true}`.
- **Impact**: `bridge.shutdown()` spuriously fails, manager always falls through to forceful kill path.
- **Fix**: Use `socket.end(() => { server.close(); cleanup(); process.exit(0); })`.

### BUG P4: `.hxx` extension missing from Rust daemon C++ dispatch (FIXED)
- **Severity**: Low (already fixed in this session)
- **File**: `parsers/rust/src/main.rs:224`
- **Description**: Registry registered `.hxx` for C++ NativeExtractor but Rust daemon's match arm didn't include `"hxx"`. Files fell back to regex.
- **Status**: **FIXED** -- added `"hxx"` to match arm.

---

## Regex Direct Usage Audit

### Status: PASS -- No bugs found

All production code paths go through `create_default_registry()` which wraps every non-Python extractor in `NativeExtractor`. Direct regex extractor usage only appears in:

1. **NativeExtractor fallback parameters** (registry factory functions)
2. **ImportError fallback path** in `create_default_registry()`
3. **Test files** (unit testing regex extractors directly)
4. **Inheritance** (`javascript.py` and `react.py` extend `TypeScriptExtractor`)

The `DeltaGraphBridge` in `streamrag/bridge.py` uses `self._registry` (from daemon's `create_default_registry()`) or falls back to `streamrag.extractor.extract()` which also calls `create_default_registry()`. Both paths go through native wiring.

---

## Test Suite Bugs

### BUG T1: `test_socket_dir_created` is tautological
- **Severity**: Medium
- **File**: `tests/test_parser_manager.py:69`
- **Description**: Contains dead `with patch("os.makedirs"): pass` block. Only asserts `hasattr(mgr, "_socket_dir")` and `endswith("parsers")` -- both always true. A duplicate test at line 85 correctly covers this.
- **Impact**: False confidence that directory creation works.
- **Fix**: Delete this test (line 85's test properly covers it).

### BUG T2: `test_encode_parse_request` and `test_encode_ping` have no meaningful assertions
- **Severity**: Medium
- **File**: `tests/test_parser_protocol.py:7,46`
- **Description**: Both only assert `isinstance(data, bytes)`. Would pass if `encode_request` returned `b""` or arbitrary bytes.
- **Impact**: Bugs in field serialization go undetected.
- **Fix**: Decode with `msgpack.unpackb()` and assert field contents.

### BUG T3: `test_stop_terminates_process` never exercises graceful shutdown
- **Severity**: Medium
- **File**: `tests/test_parser_manager.py:189`
- **Description**: Mock's `shutdown()` returns `MagicMock` (not a coroutine). `_run_async(bridge.shutdown())` raises `ValueError` which is silently caught. Test only verifies the `terminate()` fallback path.
- **Impact**: Graceful shutdown via socket could be completely broken without test detection.
- **Fix**: Use `AsyncMock` for `bridge.shutdown()` or mock `_run_async`.

### BUG T4: `test_ensure_running_pings_existing` tests mock behavior only
- **Severity**: Medium
- **File**: `tests/test_parser_manager.py:294`
- **Description**: Patches both `NativeParserBridge` AND `asyncio.run`. Test would pass even if `ensure_running` called `bridge.shutdown()` instead of `bridge.ping()`.
- **Impact**: Wrong method call in `ensure_running` would go undetected.
- **Fix**: Mock `_run_async` instead of `asyncio.run`, assert it was called with `bridge.ping()`.

### BUG T5: `test_decode_response` tests msgpack library, not application code
- **Severity**: Low
- **File**: `tests/test_parser_protocol.py:12`
- **Description**: Tests `msgpack.unpackb(msgpack.packb(data)) == data` -- a library round-trip, not custom logic.
- **Impact**: No additional coverage beyond what msgpack's own tests provide.
- **Fix**: Test `encode_request` -> `decode_response` round-trip or test edge cases.

### BUG T6: Hardcoded JDK path in Java integration tests
- **Severity**: Low
- **File**: `tests/test_java_native.py:22`
- **Description**: `_JAVA_HOME` hardcoded to `/opt/homebrew/Cellar/openjdk/25.0.2/...`. Any JDK update silently skips all 17 Java tests.
- **Impact**: Java integration tests stop running without warning after JDK updates.
- **Fix**: Use `os.environ.get("JAVA_HOME", fallback)` or `shutil.which("java")`.

### BUG T7: ImportError fallback test only patches first factory
- **Severity**: Low
- **File**: `tests/test_native_wiring.py:177`
- **Description**: Only patches `_create_native_react_extractor` (the first call in `try`). Never tests mid-sequence ImportError where some native extractors are already registered before the `except` block overwrites them (see BUG R1).
- **Impact**: Doesn't catch the duplicate-registration bug from partial ImportError.
- **Fix**: Add test that patches a middle factory and verifies no duplicate registrations.

---

## Priority Fix Order

| Priority | Bug | Effort | Impact |
|----------|-----|--------|--------|
| 1 | **R1** Partial ImportError overwrites native extractors | Small | Prevents silent degradation |
| 2 | **D1** `handle_shutdown` loop.stop() aborts cleanup | Small | Prevents orphaned processes |
| 3 | **P1** Java daemon shutdown never unblocks accept | Small | Enables clean Java daemon shutdown |
| 4 | **D2** `handle_shutdown` missing `stop_all()` | Small | Defense-in-depth for D1 |
| 5 | **P2** Java structureHash replaces all occurrences | Small | Fixes rename detection for Java |
| 6 | **R2** `.h` routing mismatch (C vs C++) | Small | C++ headers parsed correctly |
| 7 | **D3** `start()` spins 10s on dead process | Small | Faster startup failure detection |
| 8 | **P3** TS daemon exit before flush | Small | Clean TS daemon shutdown |
| 9 | **D4** Executor permanently destroyed | Small | In-process restart support |
| 10 | **D5** External daemons not tracked | Medium | Prevents process accumulation |
| 11 | **R3** Java packEntity type handling | Medium | Future-proofs Java daemon |
| 12 | **T1-T7** Test fixes | Medium | Improves test reliability |
| 13 | **R4** Java getStr type check | Small | Defensive coding |
