# native-parsers: notes (read-only review, StreamRAG 3.0.0, branch docs/architecture)

Paths are relative to <repo>.

## 1. What it is
Three helper processes (Node, Rust binary, JVM) that parse non-Python source and return entity dicts
to the project daemon over Unix sockets. Python side: streamrag/parsers/{protocol,bridge,wrapper,manager}.py (613 lines).
Servers: parsers/typescript/src (server.ts 123, parser.ts 1061, receivers.ts 112), parsers/rust/src (main.rs 382,
rust_parser.rs 2012, c_parser.rs 1047, cpp_parser.rs 1482), parsers/java/src/main/java/streamrag (Server.java 299, Parser.java 560).

## 2. Request path today
1. daemon.py:266 builds ParserDaemonManager(project_root=_PLUGIN_ROOT); daemon.py:256 builds the extractor registry.
2. daemon.py:120-124 _PARSER_EXTENSIONS maps parser name -> extensions.
3. daemon.py:571-580 _start_parsers_for: for each parser whose extensions are present and not in _parsers_tried,
   add to _parsers_tried, call manager.ensure_running(lang). Called from first index (daemon.py:557, in executor thread),
   and from _apply_content (535) and _process_file_change (918) on the calling thread.
4. manager.py:189-208 ensure_running: under a threading.Lock (in-process only), if socket file exists ping with 2 s timeout;
   on success reuse; otherwise stop() then start().
5. manager.py:67-144 start: unlink existing socket (79-80); command from DAEMON_COMMANDS (26-30) + socket path;
   relative paths with a separator resolved against project root (87-88); macOS DYLD_LIBRARY_PATH for rust (94-103);
   Popen with stdout/stderr DEVNULL, start_new_session=True (105-112); write PID file (116-117);
   poll for socket file every 0.1 s up to 100 times (120-126); on failure kill and remove PID file (134-141).
6. registry.py:100 _SOCKET_DIR = ~/.claude/streamrag/parsers evaluated at import. registry.py:103-205 seven factories, each
   building its own NativeParserBridge and a NativeExtractor with a fallback. registry.py:219-233 registers them.
7. bridge/_original.py:329 `ext.extract(source, file_path)` is the single call site into NativeExtractor.
8. wrapper.py:133-159 extract: encode utf-8, _run_async(bridge.parse) ; if not None convert dicts, augment IPC calls, return;
   else or on exception call fallback.extract; if that raises return [].
9. wrapper.py:52-61 _run_async: submit asyncio.run(coro) to a shared 4-thread pool (35-49), wait 10 s.
10. bridge.py:64-92 parse: sha256(source+file_path)[:16]; if equals stored hash for the path return cached list;
    else _send_request("parse"); on ok store in an LRU of 500 paths (83-87); on not-ok or exception return None.
11. bridge.py:103-125 _send_request: new connection per request, 5 s timeout on connect, header, body separately;
    response capped at 64 MB (14, 116-117).
12. protocol.py:13-17 request {"action","source"(bin),"file_path"}; 26-28 4-byte big-endian length prefix; msgpack imported lazily (15, 22).
13. Servers: actions ping / shutdown / parse.
    - TS server.ts:22-51 handleRequest; 77-110 framing loop; 61 pid path; 97-103 shutdown; 119-120 signals. parser.ts:1029-1053 parseTypeScript,
      104-110 script kind by extension, 99 hash = sha256 hex[:12].
    - Rust main.rs:138-185 handle_request; 187-250 handle_parse dispatch by extension (rs / c / cpp cc cxx hpp hh hxx h);
      70-95 try_read_frame; 257-297 connection loop; 303-382 main. rust_parser.rs:725-743 syn::parse_file, error -> ok:false.
      c_parser.rs:587-640, cpp_parser.rs:903-952 libclang under CLANG_MUTEX (c_parser.rs:15).
    - Java Server.java:33-67 accept loop, thread per connection (57); 93-149 framing; 104 frame cap 64 MB; 163-193 handleRequest.
      Parser.java:106-122 JavaParser at JAVA_17, unsuccessful parse throws.
14. Shutdown: daemon.py:680-689 _stop_parsers_if_unused: if any other daemon_*.sock in the state dir accepts a connection, do nothing;
    else manager.stop_all(). Called at daemon.py:803 and 1892.
    manager.py:210-228 stop_all stops tracked then every known language, then shuts the thread pool.
    manager.py:146-187 stop: shutdown request over socket, terminate/kill tracked proc, else SIGTERM the PID from the PID file, unlink files.

## 3. Shipping state
- parsers/typescript/dist/server.js tracked (git ls-files); package.json build = esbuild bundle. CI builds and typechecks it (.github/workflows/correctness.yml:22-26).
- parsers/java/target/parser.jar tracked (parsers/java/.gitignore: "parser.jar is shipped so users need no build step"). pom.xml:14-15 Java 17. No CI step builds or checks it.
  Last commit touching parsers/java/src: f670aed2 (2026-02-16); last touching the jar: ad29fa86 (2026-02-16) then b4a349ad (2026-12-25).
- parsers/rust/target not tracked (parsers/rust/.gitignore "/target"); binary absent in this checkout. Needs cargo + libclang (Cargo.toml: clang = "2"). No CI step.
- msgpack: scripts/launch.py:27 in REQUIREMENTS; pyproject.toml:35 optional extra "parsers".
- cli.py:133-139 doctor: TS = `node` on PATH, Java = `java` on PATH, C/C++ = binary file exists.

## 4. Problems (evidence)
P1 Parsers are machine-wide, their lifecycle is coordinated only inside one process.
   Socket dir is global (manager.py:53, registry.py:100) while there is one daemon per project. ensure_running's lock is threading.Lock (manager.py:43,197).
   start unlinks any existing socket (manager.py:79-80) and every server also unlinks it (server.ts:57-59, main.rs:309-311, Server.java:38).
   Two project daemons starting together can each start a parser; the second removes the first's socket and overwrites its PID file;
   the first process keeps running with no path to it. It was started with start_new_session (manager.py:111) and the servers have no idle exit.
P2 A slow ping kills a parser other projects are using. ensure_running pings with 2 s (manager.py:201-202) and on failure calls stop (207),
   which sends shutdown, then SIGTERMs the PID file's process (171-180). The TS server parses synchronously on its only thread (server.ts:42, 77-110).
P3 No restart after a parser dies. _parsers_tried is add-once (daemon.py:574-576). After a crash every file goes to the fallback for the rest of the daemon's life.
   Nothing reports it: no status field mentions parsers (grep of daemon.py for cache_stats/is_running outside parsers/: none); is_running (manager.py:230) and cache_stats (bridge.py:38) have no callers outside tests.
P4 Fallback is silent and can change the graph. wrapper.py:142-152 logs at debug. Each extractor hashes the text span it extracted
   (native c_parser.rs:141-142, parser.ts:99; fallback regex_base.py:190-195, rust_ast.py:535-536). Nothing guarantees the native and fallback
   extractors find the same entities or spans, and nothing records which extractor produced a file's nodes, so a switch can present unchanged code as changed.
   (Not measured here: how often spans differ.)
P5 A hung parser costs up to 10 s per file with no breaker. wrapper.py:52-61 (10 s) over bridge.py 5 s timeouts per step; future.cancel() (60) cannot stop a running thread;
   pool is 4 threads (47). The extract call blocks the caller: daemon.py:535/918 run on the daemon's thread.
P6 C and C++: missing libclang returns ok:true with only includes and macros (c_parser.rs:606-614, cpp_parser.rs:922-929). The wrapper treats ok as success (wrapper.py:138), so the regex fallback, which would find functions, is never used.
P7 Any syntax error in Rust or Java discards the native result. rust_parser.rs:733-743 and Parser.java:116-122 return an error; bridge returns None (bridge.py:89); wrapper falls back to tree-sitter/regex.
   So a file flips extractor while it is mid-edit and flips back when it parses (see P4). TS is tolerant (ts.createSourceFile, parser.ts:1036).
P8 Cache entries are mutated by the caller. wrapper.py:204 passes the cached dict's `calls` list into ASTEntity; _augment_ipc_calls appends to it (wrapper.py:178). Verified with a snippet: the source dict gained 'saved'. bridge.py:75 returns the same list on a hit.
   Lists uses/inherits/type_refs/params/decorators (205-211) are shared the same way.
P9 Six bridges, six caches for two sockets. registry.py:109,124,139 (typescript.sock) and 154,169,184 (rust.sock) each construct a bridge; verified 3 distinct bridge objects for .ts/.tsx/.js.
   Each cache holds up to 500 files of entity dicts (bridge.py:15), no byte limit; clear_cache (46) has no caller in streamrag/; a deleted file's entry stays until evicted.
P10 The ImportError fallback in create_default_registry is dead. registry.py:228-233 catches ImportError from the native factories, but msgpack is imported lazily (protocol.py:15,22)
    and the parsers package has no other optional import. Verified: with msgpack blocked all seven are still NativeExtractor. Without msgpack every parse raises inside bridge.parse, is swallowed (bridge.py:90-92), and falls back per file.
P11 PID file handling. Written by both the manager (manager.py:116-117) and each server (server.ts:115, main.rs:327, Server.java:45). stop() SIGTERMs whatever PID is in the file without checking what it is (manager.py:176-178).
    Rust and Java derive the PID path with replace(".sock", ".pid") on the whole path (main.rs:48, Server.java:35); TS anchors it (server.ts:61).
P12 Start failures are undiagnosable. stdout/stderr to DEVNULL (manager.py:109-110); an early exit logs two warnings, the second saying "did not create socket within timeout" (124, 129-133).
    The exception path (142-144) leaves the PID file and _processes entry. Readiness = socket file exists (121), not a ping.
P13 No request size limit on the client or in TS/Rust. bridge.py only caps responses (116). server.ts:78 concatenates every chunk; main.rs:276 extends without limit. Java caps at 64 MB and drops the connection without an answer (Server.java:104-106).
    (The daemon skips files over MAX_FILE_BYTES before this, daemon.py:524-526, so the gap matters for other callers such as benchmarks.)
P14 Three copies of the extension table: daemon.py:120-124, registry.py extensions (112,127,142,157,172,187,202), main.rs:193-224 and parser.ts:104-110. Two copies of the socket dir (manager.py:53, registry.py:100) held together by a test (tests/test_native_wiring.py:288-305).
    ParserDaemonManager(socket_dir=...) (manager.py:32) is not seen by the registry.
P15 No version in the protocol. ping returns {ok:true} only (server.ts:26-27, main.rs:158-161, Server.java:173). ensure_running reuses any parser that answers (manager.py:202-203), including one left by an older install.
    Version strings are unrelated: package.json 1.0.0, Cargo.toml 0.1.0, pom.xml 1.0.0, plugin 3.0.0.
P16 IPC regex applied to every native language. wrapper.py:23-25 and 140: `on("x")`, `listen("x")`, `emit("x")`, `dispatch("x")`, `invoke("x")` add x to calls for Java, C, C++, Rust too. Comment says it duplicates RegexExtractor._IPC_CALL_PATTERN.
P17 Doctor reports more than it checks. cli.py:133-136 says "full parser" when node/java are on PATH; it does not check Node 18, Java 17 (pom.xml:14), the jar, or that the parser answers.
P18 Java server: non-daemon thread per connection, unbounded (Server.java:57); catch (Exception) at 186 and 144 does not cover StackOverflowError from deep nesting.
P19 Tests: test_parser_manager.py mocks Popen; no test covers two managers on one socket dir, _stop_parsers_if_unused, or restart after death (grep: no test references _stop_parsers_if_unused).
    The real-parser tests (tests/test_*_native.py) skip when the binary is missing; CI builds only the TS one, so Rust/C/C++/Java parsers are never exercised in CI.
P20 shared jar/bundle freshness is by convention (CLAUDE.md: "run npm run build there and commit dist/server.js"); CI rebuilds TS but nothing compares the jar with its sources.

## 5. Things checked and found fine
- Hash prefix length is 12 hex in all three (parser.ts:99, c_parser.rs:72-80, Parser.java:546-553), matching models.py:15-16.
- libclang access is serialized and survives a poisoned lock (c_parser.rs:603, cpp_parser.rs:919).
- _stop_parsers_if_unused leaves parsers alone while another project daemon is live (daemon.py:680-689).
- Benchmark isolates HOME before starting its own parser (benchmarks/accuracy/run.py:156-159).
