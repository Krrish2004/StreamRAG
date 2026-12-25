# Native parser processes

A native parser is a helper process, written in another language, that parses source files Python has no parser for
and returns the entities it found (functions, classes, variables, imports). Today there are three: a Node.js process
for TypeScript and JavaScript, a Rust binary for Rust, C and C++, and a JVM process for Java. The language registry
(`streamrag/languages/registry.py`) wraps each non-Python extractor around one of them, and the project daemon
starts and stops them.

| File | What it holds |
|---|---|
| `streamrag/parsers/protocol.py` | Request and reply encoding (msgpack) and the 4-byte length prefix |
| `streamrag/parsers/bridge.py` | `NativeParserBridge`: socket client with a parse cache |
| `streamrag/parsers/wrapper.py` | `NativeExtractor`: calls the bridge, falls back to another extractor |
| `streamrag/parsers/manager.py` | `ParserDaemonManager`: starts, pings and stops the three processes |
| `parsers/typescript/src/` | Node server (`server.ts`) and extraction with the TypeScript compiler (`parser.ts`) |
| `parsers/typescript/dist/server.js` | The built bundle, tracked in git |
| `parsers/rust/src/` | Rust server (`main.rs`) with `syn` for Rust and libclang for C and C++ |
| `parsers/java/src/`, `parsers/java/target/parser.jar` | JVM server and JavaParser extraction; the jar is tracked in git |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-native-parsers-dark.webp">
  <img alt="Target design. TypeScript and JavaScript files go to the daemon, which owns one Node parser as a child process and talks to it over stdin and stdout. tree-sitter, inside the daemon, is the fallback when the child is not running. The socket and PID files, the Rust binary and the JVM parser are each marked with a cross: deleted." src="../figures/m-native-parsers-light.webp">
</picture>

## Today

Terms. A **socket file** is a Unix socket on disk that a parser listens on. A **PID file** holds a parser's process
id. The **fallback** is the tree-sitter or regex extractor that `NativeExtractor` calls when the native parser gives
no result.

**Wiring.**

1. The daemon builds the extractor registry once (`streamrag/daemon.py:256`) and one `ParserDaemonManager` whose
   root is the plugin folder (`streamrag/daemon.py:266`).
2. `create_default_registry` registers seven native-backed extractors and catches `ImportError` to use the plain
   extractor (`streamrag/languages/registry.py:219-233`). Each factory builds its own `NativeParserBridge`: three on
   `typescript.sock` (`streamrag/languages/registry.py:109,124,139`), three on `rust.sock`
   (`streamrag/languages/registry.py:154,169,184`) and one on `java.sock` (`streamrag/languages/registry.py:199`).
3. The socket folder is `~/.claude/streamrag/parsers`. It is written twice: `streamrag/languages/registry.py:100`,
   evaluated at import, and `streamrag/parsers/manager.py:53`. A test holds the two equal
   (`tests/test_native_wiring.py:288-305`).

**Starting a parser.**

4. `_PARSER_EXTENSIONS` maps each parser to its extensions (`streamrag/daemon.py:121-125`).
5. `_start_parsers_for` starts a parser when one of its extensions is present. It adds the parser's name to
   `_parsers_tried` first and never tries that name again (`streamrag/daemon.py:571-580`). The first index calls it
   in an executor thread (`streamrag/daemon.py:557`); `_apply_content` and `_process_file_change` call it inline
   (`streamrag/daemon.py:535,918`).
6. `ensure_running` holds a `threading.Lock`, which protects one process only (`streamrag/parsers/manager.py:43,197`).
   When the socket file exists it pings, with 2 s allowed for the connect and for each read, and reuses the parser on
   success (`streamrag/parsers/manager.py:199-203`; `streamrag/parsers/bridge.py:105-118`). On a failed ping it calls
   `stop`, then `start` (`streamrag/parsers/manager.py:206-208`).
7. `start` removes an existing socket file (`streamrag/parsers/manager.py:79-80`), builds the command from
   `DAEMON_COMMANDS` (`streamrag/parsers/manager.py:26-30,83`), and runs it with stdout and stderr sent to `/dev/null`
   and in a new session (`streamrag/parsers/manager.py:105-112`). It writes a PID file
   (`streamrag/parsers/manager.py:116-117`) and waits for the socket file to appear, checking 100 times at 0.1 s
   intervals (`streamrag/parsers/manager.py:120-126`). When it does not appear, the process is killed and the PID file
   removed (`streamrag/parsers/manager.py:134-141`).
8. Each server also removes an existing socket file and writes the PID file itself
   (`parsers/typescript/src/server.ts:57-59,115`; `parsers/rust/src/main.rs:309-311,327`;
   `parsers/java/src/main/java/streamrag/Server.java:38,45`).

**Parsing one file.**

9. The update pipeline calls `ext.extract(source, file_path)` (`streamrag/bridge/_original.py:329`).
10. `NativeExtractor.extract` encodes the text as UTF-8 and runs `bridge.parse` through `_run_async`
    (`streamrag/parsers/wrapper.py:136-137`). `_run_async` submits `asyncio.run` to a shared pool of 4 threads and
    waits 10 s (`streamrag/parsers/wrapper.py:47,52-61`).
11. `bridge.parse` hashes text plus path. When the hash equals the one stored for that path, it returns the cached list
    (`streamrag/parsers/bridge.py:70-75`). Otherwise it sends a `parse` request and stores the answer in a cache of 500
    paths, least recently used out first (`streamrag/parsers/bridge.py:15,74,79-88`). A reply that is not `ok`, or an
    exception, returns `None` (`streamrag/parsers/bridge.py:89-92`).
12. `_send_request` opens a new connection per request with a 5 s timeout on connect and on each read
    (`streamrag/parsers/bridge.py:21,105-118`). A reply over 64 MB raises (`streamrag/parsers/bridge.py:14,116-117`).
13. The request is `{"action", "source", "file_path"}` in msgpack behind a 4-byte big-endian length
    (`streamrag/parsers/protocol.py:13-17,26-28`). msgpack is imported inside the functions
    (`streamrag/parsers/protocol.py:15,22`).
14. Each server knows three actions: `ping`, `shutdown`, `parse` (`parsers/typescript/src/server.ts:25-49`;
    `parsers/rust/src/main.rs:157-172`; `parsers/java/src/main/java/streamrag/Server.java:172-190`). The Rust server
    picks `syn` or libclang from the extension and answers `ok: false` for any other extension
    (`parsers/rust/src/main.rs:187-250`).
15. A non-`None` answer is turned into `ASTEntity` objects, and a regular expression adds string arguments of
    `invoke`, `emit`, `dispatch`, `listen`, `on` and `once` to `calls` (`streamrag/parsers/wrapper.py:23-25,138-141`).
16. On `None` or an exception, `extract` calls the fallback; when the fallback raises too, it returns an empty list
    (`streamrag/parsers/wrapper.py:142-159`). The logging is at debug level only: the bridge logs a failed request
    (`streamrag/parsers/bridge.py:90-92`) and `extract` logs an exception such as the 10 s timeout
    (`streamrag/parsers/wrapper.py:142-148`). A reply that is not `ok` is logged nowhere
    (`streamrag/parsers/bridge.py:89`). Run in a temporary home, a reply of `{ok: false}` gave the fallback's result and
    no log line.

**Stopping.**

17. On exit the daemon calls `_stop_parsers_if_unused` (`streamrag/daemon.py:803,1892`). When another project's
    daemon socket accepts a connection, nothing is stopped; otherwise `stop_all` runs (`streamrag/daemon.py:680-689`).
18. `stop` sends `shutdown`, terminates the process it started, or else sends SIGTERM to the process id in the PID file,
    then removes both files (`streamrag/parsers/manager.py:146-187`). `stop_all` does this for every known parser and
    shuts the thread pool (`streamrag/parsers/manager.py:210-228`).

**What is shipped.**

19. `parsers/typescript/dist/server.js` is tracked, and CI rebuilds it and fails on a difference
    (`.github/workflows/correctness.yml:25-26`). `parsers/java/target/parser.jar` is tracked
    (`parsers/java/.gitignore:1-3`); no CI step builds it. The Rust binary is not tracked
    (`parsers/rust/.gitignore:1`) and needs libclang (`parsers/rust/Cargo.toml:9`).
20. `streamrag doctor` reports "full parser" for TypeScript and Java when `node` or `java` is on PATH, and for C and
    C++ when the binary file exists (`streamrag/cli.py:133-139`).

## Contracts

- **`NativeExtractor.extract(source, file_path) -> List[ASTEntity]`** never raises: it returns native entities,
  fallback entities or an empty list (`streamrag/parsers/wrapper.py:133-159`). The caller cannot tell which.
- **`ParserDaemonManager`**: `ensure_running(language) -> bool`, `start`, `stop`, `stop_all`, `socket_path`,
  `pid_path`, `is_running` (`streamrag/parsers/manager.py:57-63,67,146,189,210,230`). The daemon uses
  `ensure_running` and `stop_all` (`streamrag/daemon.py:578,689`). The accuracy benchmark uses `start` after pointing
  `HOME` at a temporary folder (`benchmarks/accuracy/run.py:155-159`).
- **Wire format**: a 4-byte big-endian length, then msgpack. Request `{"action": str, "source": bytes, "file_path":
  str}`, reply `{"ok": bool, "entities": list, "error": str}` (`streamrag/parsers/protocol.py:3-6,13-28`).
- **Entity dict**: the keys read by `_dict_to_entity` are `entity_type`, `name`, `line_start`, `line_end`,
  `signature_hash`, `structure_hash`, `calls`, `uses`, `inherits`, `imports` (pairs), `type_refs`, `type_context`,
  `params`, `decorators`, `old_name`; a missing key gets a default (`streamrag/parsers/wrapper.py:184-213`).
- **Paths on disk**: `<socket folder>/<language>.sock` and `<language>.pid` (`streamrag/parsers/manager.py:57-63`), with
  the socket folder written a second time in the registry (`streamrag/languages/registry.py:100`).
- **Command lines**: `node parsers/typescript/dist/server.js --socket <path>`, the Rust binary
  `parsers/rust/target/release/streamrag-parser` (built locally, not in the repository) and `java -jar
  parsers/java/target/parser.jar` (`streamrag/parsers/manager.py:26-30`). The Rust binary's path is joined to the plugin
  folder; `node` and `java` are found on PATH and their relative arguments resolve because the process runs with the
  plugin folder as its working directory (`streamrag/parsers/manager.py:87-88,107`).
- **Ping** answers `{ok: true}` and nothing else (`parsers/typescript/src/server.ts:26-27`;
  `parsers/rust/src/main.rs:158-161`; `parsers/java/src/main/java/streamrag/Server.java:173`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| The runtime or binary is missing | `start` logs one warning and returns `False` (`streamrag/parsers/manager.py:142-144`); the name stays in `_parsers_tried` (`streamrag/daemon.py:576`); every file then fails to connect and uses the fallback (`streamrag/parsers/bridge.py:90-92`, `streamrag/parsers/wrapper.py:150-152`) | No `node` on PATH switches the parser off at once. Ping reports `parsers.typescript` as `fallback(node_missing)`, the daemon state stays `ready`, and answers that touch a TypeScript or JavaScript file stored with tier `tree-sitter` carry a `fallback_parser` notice (D-37, D-20, D-08). Rust, C, C++ and Java need no runtime and no binary: tree-sitter parses them (D-37) |
| A parser dies while the daemon runs | Never started again (`streamrag/daemon.py:574-576`); each file fails to connect, the bridge logs at debug (`streamrag/parsers/bridge.py:90-92`) and the fallback runs (`streamrag/parsers/wrapper.py:150-152`) | A parser failure. `NodeParser` waits 1 s before the next start after the first failure in a row and 5 s after the second (design constants). The third switches the parser off for the daemon's life with `fallback(crashed)`. One parsed file resets the count. While the parser waits or is off, files use the fallback and are stored with tier `tree-sitter` (D-37) |
| A parser hangs | Each file waits for the bridge's 5 s read timeout (`streamrag/parsers/bridge.py:21,114`), and never longer than the 10 s limit of `_run_async` (`streamrag/parsers/wrapper.py:52-61`), then falls back (`streamrag/parsers/wrapper.py:150-152`). Run in a temporary home against a socket that accepts and never answers, one file took 5.0 s | A request not answered within `EXTRACT_BUDGET_S = 5` seconds (design constant), counted from the moment the request is written, gives that file `failed/timeout`, and the file keeps its last good nodes. `NodeParser` kills the child and starts a new one for the next request with no wait. A timeout does not count as a parser failure (D-29, D-37) |
| Another daemon's ping takes over 2 s | That daemon stops the shared parser, by `shutdown` and by SIGTERM to the PID file's process (`streamrag/parsers/manager.py:201-207,171-180`) | No parser is shared, so no other daemon can stop it. The `ping` and `shutdown` actions are deleted (D-37) |
| Two daemons start the same parser together | The second removes the first's socket file (`streamrag/parsers/manager.py:79-80`, `parsers/typescript/src/server.ts:57-59`); the first process keeps running in its own session (`streamrag/parsers/manager.py:111`) | Each daemon starts its own child (D-37) |
| A TypeScript or JavaScript file has a syntax error | The Node parser builds the tree with `ts.createSourceFile` and reads no diagnostics (`parsers/typescript/src/parser.ts:1034-1042`), so the server answers `ok: true` with the entities of the tolerant parse (`parsers/typescript/src/server.ts:42-43`) | The Node server reads the parse diagnostics of the source file it created and answers `{ok: false, kind: "syntax"}` when there is at least one. The file gets `failed/syntax` and keeps its last good nodes. The tree-sitter fallback gives the same result when the root of the tree has an error (D-37, D-29) |
| A Rust or Java file has a syntax error | The parser answers `ok: false` (`parsers/rust/src/rust_parser.rs:733-743`; `parsers/java/src/main/java/streamrag/Parser.java:116-122` with `parsers/java/src/main/java/streamrag/Server.java:186-187`), the bridge returns `None` (`streamrag/parsers/bridge.py:89`) and the fallback parses the file (`streamrag/parsers/wrapper.py:152`) | Both native parsers are deleted. A tree-sitter tree whose root has an error gives `failed/syntax`, and the file keeps its last good nodes (D-37, D-29) |
| libclang is missing | C and C++ answers are `ok: true` with includes and macros only (`parsers/rust/src/c_parser.rs:598-614`, `parsers/rust/src/cpp_parser.rs:914-929`); the fallback is not used (`streamrag/parsers/wrapper.py:138`) | The binary is deleted; C and C++ use tree-sitter. The walker skips every top-level declaration whose subtree holds an error node and returns `ok` with the rest (D-37) |
| msgpack is not installed | Every parse raises inside `bridge.parse` (`streamrag/parsers/protocol.py:15`), is swallowed (`streamrag/parsers/bridge.py:90-92`) and falls back | msgpack is a base dependency (D-03, D-37) |
| The fallback raises too | An empty list (`streamrag/parsers/wrapper.py:153-159`), which the caller reads as "no entities" | `failed/parser_error` from the guard, logged at warning with the path (D-29) |
| A parser from an older install is still running | Reused when it answers ping (`streamrag/parsers/manager.py:199-203`) | No parser outlives its daemon, so none is reused. The child's first frame is `{hello: {protocol: 1, typescript: "<compiler version>"}}`. A missing first frame within 10 s (design constant) or another `protocol` value is a start failure with the reason logged, and a first frame with another `protocol` value gives `fallback(protocol_mismatch)` (D-37) |
| The parser prints an error and exits at start | Output is discarded (`streamrag/parsers/manager.py:109-110`); two warnings are logged (`streamrag/parsers/manager.py:124,129-133`) | A reader thread copies each line of the child's stderr into the daemon log with the prefix `parser:`. There is no parser log file (D-37, D-02). Each parser start is logged (D-21) |
| The source is larger than the limits | The daemon's file reader skips a file over `MAX_FILE_BYTES`, 1,000,000 bytes (`streamrag/daemon.py:76,526`). The parser client has no size check of its own (`streamrag/parsers/bridge.py:110-112`); the Java server closes the connection above 64 MB with no reply (`parsers/java/src/main/java/streamrag/Server.java:104-106`) | The guard answers `unsupported/too_large` for a source over `MAX_SOURCE_BYTES = 1_000_000` bytes (existing value, today named `MAX_FILE_BYTES`) on every tier. Discovery compares the `os.stat` size with the same constant before any read (D-29, D-19) |
| The daemon exits | Parsers are stopped unless another daemon socket is live (`streamrag/daemon.py:680-689`) | The child exits when its stdin closes; daemon exit leaves no child process (D-37) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| Parsers are shared by every project on the machine, but only a lock inside one process coordinates them. Two daemons race, and the loser's parser keeps running with no socket | `streamrag/parsers/manager.py:43,53,79-80,111,197`; `parsers/typescript/src/server.ts:57-59`; `parsers/rust/src/main.rs:309-311`; `parsers/java/src/main/java/streamrag/Server.java:38` | High | D-37 |
| One daemon's failed 2 s ping stops a parser other projects are using. The Node server parses on its only thread, so a long parse delays ping | `streamrag/parsers/manager.py:201-207,171-180`; `parsers/typescript/src/server.ts:42,77-110` | High | D-37 |
| A parser that dies is never started again, and nothing reports it. `is_running` and `cache_stats` have no caller outside this package | `streamrag/daemon.py:574-576`; `streamrag/parsers/manager.py:230`; `streamrag/parsers/bridge.py:38` | High | D-37 |
| The switch to the fallback is logged at debug level or not at all (a reply that is not `ok` logs nothing), and nothing records which extractor produced a file's nodes | `streamrag/parsers/bridge.py:89-92`; `streamrag/parsers/wrapper.py:142-152` | High | D-37, D-29, D-08 |
| A C or C++ file parsed without libclang counts as a success with includes and macros only | `parsers/rust/src/c_parser.rs:598-614`; `parsers/rust/src/cpp_parser.rs:914-929`; `streamrag/parsers/wrapper.py:138` | High | D-37 |
| A syntax error in Rust or Java sends the file to another extractor while it is being edited, and back when it parses | `parsers/rust/src/rust_parser.rs:733-743`; `parsers/java/src/main/java/streamrag/Parser.java:116-122`; `streamrag/parsers/bridge.py:89`; `streamrag/parsers/wrapper.py:152` | Medium | D-37, D-29 |
| The Node parser never reports a syntax error. It builds the tree with the tolerant `ts.createSourceFile` and reads no diagnostics, so a broken save replaces good nodes with partial ones. No file under `parsers/typescript/src` names `parseDiagnostics` or `getSyntacticDiagnostics` | `parsers/typescript/src/parser.ts:1034-1042`; `parsers/typescript/src/server.ts:42-43` | High | D-37, D-29 |
| A hung parser costs 5 s per file (measured once, see Failure behaviour) and at most 10 s. `future.cancel()` does not stop a running thread, and the pool has 4 threads | `streamrag/parsers/bridge.py:21,114`; `streamrag/parsers/wrapper.py:47,52-61` | Medium | D-29, D-37 |
| A request and its reply carry no id. Today each request has its own connection, so the pairing holds; over one pipe pair a late reply to a timed-out request would be read as the answer to the next one | `streamrag/parsers/protocol.py:5-6`; `streamrag/parsers/bridge.py:105-118`; `parsers/typescript/src/server.ts:22-51` | Medium | D-37 |
| Up to 4 threads send parse requests at the same time, each on its own connection. One child on one pipe pair has no rule for sharing it | `streamrag/parsers/wrapper.py:47,52-61`; `streamrag/parsers/bridge.py:105-118` | Medium | D-37, D-29 |
| Cached entity lists are changed by the caller: `calls` from the cached dict is passed into `ASTEntity` and appended to | `streamrag/parsers/wrapper.py:178,204-211`; `streamrag/parsers/bridge.py:75` | Medium | D-37 |
| Seven bridges and seven caches serve three sockets. A cache holds up to 500 files with no byte limit, and `clear_cache` has no caller in `streamrag/` | `streamrag/languages/registry.py:109,124,139,154,169,184,199`; `streamrag/parsers/bridge.py:15,46` | Low | D-37 |
| The `ImportError` branch never runs: msgpack is imported inside functions, so building a native extractor cannot raise it | `streamrag/languages/registry.py:228-233`; `streamrag/parsers/protocol.py:15,22` | Low | D-37, D-03 |
| `stop` sends SIGTERM to whatever process id the PID file holds. Manager and server both write that file. Rust and Java derive its path with an unanchored replace | `streamrag/parsers/manager.py:116-117,176-178`; `parsers/typescript/src/server.ts:61,115`; `parsers/rust/src/main.rs:48,327`; `parsers/java/src/main/java/streamrag/Server.java:35,45` | Medium | D-37, D-02 |
| A failed start cannot be diagnosed: output is discarded, and "ready" means the socket file exists, not that the parser answers | `streamrag/parsers/manager.py:109-110,121,124,129-133` | Medium | D-37, D-21 |
| The protocol has no version. Ping answers `{ok: true}`, so a parser left by an older install is reused | `parsers/typescript/src/server.ts:26-27`; `parsers/rust/src/main.rs:158-161`; `parsers/java/src/main/java/streamrag/Server.java:173`; `streamrag/parsers/manager.py:199-203` | Medium | D-37 |
| The string-literal rule runs on every native language, so `on("x")` or `emit("x")` in Java, C, C++ or Rust adds `x` to `calls` | `streamrag/parsers/wrapper.py:23-25,140` | Medium | D-38 |
| The extension list exists in several places, and the socket folder in two | `streamrag/daemon.py:121-125`; `streamrag/languages/registry.py:100,112,127,142,157,172,187,202`; `parsers/rust/src/main.rs:193-224`; `parsers/typescript/src/parser.ts:104-110`; `streamrag/parsers/manager.py:53` | Low | D-38, D-37, D-02 |
| The Node server keeps its own extension table, `getScriptKind`, in TypeScript, where a check of the Python sources does not see it | `parsers/typescript/src/parser.ts:104-110` | Low | D-37, D-38 |
| The client sets no request size limit; the Java server drops an oversized frame with no reply | `streamrag/parsers/bridge.py:110-112`; `parsers/java/src/main/java/streamrag/Server.java:104-106` | Low | D-29, D-37 |
| `doctor` prints "full parser" from PATH lookups and a file check; it never asks a parser to answer | `streamrag/cli.py:133-139` | Medium | D-05 |
| The Java server starts one thread per connection with no bound | `parsers/java/src/main/java/streamrag/Server.java:57` | Low | D-37 |
| The Rust binary is not shipped and has no CI step; the jar is shipped and no CI step compares it with its sources; their tests skip when the binary or jar is absent | `parsers/rust/.gitignore:1`; `parsers/java/.gitignore:1-3`; `.github/workflows/correctness.yml:22-26`; `tests/test_c_native.py:25`; `tests/test_java_native.py:26` | Medium | D-37, D-42 |
| The accuracy benchmark starts the TypeScript parser through `ParserDaemonManager.start`, the class the target deletes | `benchmarks/accuracy/run.py:155-159` | Medium | D-41, D-18, D-37 |
| A test starts `node` itself on `typescript.sock` under the home folder's `.claude/streamrag/parsers` | `tests/test_js_modules.py:18-34` | Medium | D-42, D-37 |
| No test covers two managers on one socket folder, `_stop_parsers_if_unused`, or what the daemon does after a parser dies | `tests/test_native_wiring.py:288-305` is the only test of the shared folder; `tests/test_parser_manager.py:305` tests one manager restarting after a failed ping; no file under `tests/` names `_stop_parsers_if_unused` (`streamrag/daemon.py:680-689`) | Medium | D-37, D-42 |

## Target design

Nothing in this section is built.

**What remains.** One native parser: the Node parser for the eight extensions `.ts`, `.tsx`, `.mts`, `.cts`, `.js`,
`.jsx`, `.mjs` and `.cjs`. It uses the TypeScript compiler; its bundle `parsers/typescript/dist/server.js` stays
tracked and is rebuilt in CI (D-37, D-42). tree-sitter (`streamrag/languages/react_ast.py`) is the only fallback and
is used only when the Node parser is not running (D-37). Rust, C, C++ and Java are parsed by tree-sitter extractors
and have no native parser (D-37). Every tier is allowed to omit and never to invent (D-37).

**Files.** `streamrag/parsers/node.py` (a new file) holds one class, `NodeParser`, which owns the child process, its
start, its health and its requests. `streamrag/parsers/protocol.py` keeps the framing. The extractor for the eight
extensions is `streamrag/languages/node_ts.py` (a new file): it asks `NodeParser` and uses `react_ast.py` when
`NodeParser` is not running (D-37). The daemon has no file for the parser child; `daemon/server.py` reads the state
of `NodeParser` for ping (D-21).

**Owner and transport.** The Node parser is a child process of the project daemon. It speaks length-prefixed msgpack
frames over stdin and stdout. There are no socket files, no PID files, no `ParserDaemonManager` and no sharing
between projects; a second daemon on another project starts its own child (D-37, D-02). The child exits when its
stdin closes (D-37).

**Start.** The daemon starts the child off the loop the first time a file with one of the eight extensions is
ingested or found in loaded state (D-37). The child's first frame, sent unasked, is
`{hello: {protocol: 1, typescript: "<compiler version>"}}`. `PARSER_PROTOCOL = 1` is a constant in
`streamrag/parsers/protocol.py` and is a different number from the wire protocol of D-06. A missing first frame
within 10 s (design constant) or another `protocol` value is a start failure with the reason logged (D-37). The
first frame carries no build id (D-37). Each parser start is logged (D-21).

**Requests.** The only action is `parse`; `ping` and `shutdown` are deleted. A request is
`{id, action: "parse", source, file_path, script_kind}` and the reply echoes `id`. `script_kind` comes from the
language table of D-38, and the server's own extension table (`getScriptKind`) is deleted. `NodeParser` holds a lock
and has one request in flight; worker threads wait for the lock (D-37).

**Syntax errors.** The Node server reads the parse diagnostics of the source file it created and answers
`{ok: false, kind: "syntax"}` when there is at least one. The file gets `failed/syntax` and keeps its last good
nodes. A tree-sitter tree whose root has an error gives `failed/syntax` for TypeScript, JavaScript, Rust and Java.
C and C++ are the exception: the walker skips every top-level declaration whose subtree holds an error node and
returns `ok` with the rest (D-37, D-29).

**Timeout.** A request that is not answered within `EXTRACT_BUDGET_S = 5` seconds (design constant) gives that file
`failed/timeout`. The budget starts when the request is written, not while it waits for the lock. `NodeParser` kills
the child, so a late reply is never read as the answer to the next request, and starts a new child for the next
request with no wait. A timeout does not count as a parser failure (D-37, D-29).

**Failures.** A parser failure is a start failure, a child that exits, or a reply that cannot be decoded. After the
first failure in a row `NodeParser` waits 1 s before the next start, after the second 5 s (design constants), and
the third switches the parser off for the daemon's life. One parsed file resets the count. No `node` on PATH switches
the parser off at once. While the parser waits or is off, requests use the fallback (D-37).

**State in ping.** Ping reports `parsers: {typescript: "not_started" | "running" | "restarting" |
"fallback(<reason>)"}` with reason `node_missing`, `start_failed`, `protocol_mismatch` or `crashed` (D-37). A parser
in fallback does not make the daemon `degraded`: the state stays `ready`, and there is no `parser_off` reason (D-37,
D-20). `status` prints `parsers` from ping. `doctor` has one check that is not required: Node 18 or newer (existing
value) is on PATH and the TypeScript parser answers `hello`; the line shows `parsers` from ping (D-05). The
dashboard shows the same field (D-37).

**Notice.** Answers that touch a file with one of the eight extensions whose stored tier is `tree-sitter` carry a
`fallback_parser` notice. The daemon builds it in `daemon/notices.py` (D-37, D-08).

**Log.** A reader thread copies each line of the child's stderr into the daemon log with the prefix `parser:`. There
is no second log file (D-37, D-21, D-02).

**Tier.** Extraction returns `ExtractionResult(status, entities, reason, tier)`; the tier of this parser is `native`
(D-29). The tier that produced a file's nodes is stored per file as `ast`, `native` or `tree-sitter` and saved in
the state file as `{hash, tier}` (D-37, D-39). A file the fallback parsed, during a restart wait or with the parser
off, is stored with tier `tree-sitter`. Each time the parser enters `running`, the daemon puts every file whose
stored tier is `tree-sitter` and whose extension is one of the eight on the indexer's work queue. A parse that only
changes the tier replaces the file's nodes and relinks them; its `ChangeSet` lists added and removed names and no
changed ones, because hashes are compared only within one tier (D-37, D-28).

**Registry.** `streamrag/languages/registry.py` has one function, `build_registry(node_parser)`. The daemon builds
one registry and injects it into the bridge. The one call is in `daemon/ingest.py`, shared by the daemon's start and
by `index_project`, which the accuracy benchmark uses and which closes its `NodeParser` on exit (D-37, D-18, D-41).
Tests build their own registry, and no test starts `node` or opens a parser socket itself (D-37, D-42).

**Limits.** One guard, `registry.extract(file_path, source)`, is the only way an extractor is called. It answers
`unsupported/too_large` for a source over `MAX_SOURCE_BYTES = 1_000_000` bytes (existing value, today named
`MAX_FILE_BYTES`), runs the tier's `extract` in its own pool of `EXTRACT_WORKERS = 4` threads (design constant),
waits at most `EXTRACT_BUDGET_S = 5` seconds (design constant), and maps every exception to a reason (D-29). A
protocol failure of the Node parser is `failed/parser_error` (D-29). The daemon's worker pool runs `bridge.extract`
(D-10). msgpack is a base dependency (D-03, D-37).

**The string-literal rule.** It is a flag per language in `streamrag/languages/table.py` (a new file), on for the
`js` family only and only for `invoke('name')`. The names go in the entity's `ipc_calls` field and nowhere else.
Matching of `on()` and `emit()` is deleted (D-38).

**Hashes.** The Node parser applies the rule of `short_hash`: the first 16 hexadecimal characters of the SHA-256,
taken over the leaf tokens of the declaration without comment tokens (D-38).

**Deleted.**

- The Rust, C and C++ binary, `parsers/rust` (D-37).
- The JVM parser, `parsers/java`, its tracked jar and the jar assertion at `tests/test_cli.py:74` (D-37).
- `streamrag/parsers/manager.py`, `streamrag/parsers/bridge.py` and `streamrag/parsers/wrapper.py`, with the socket
  and PID files and the parse cache of `NativeParserBridge` (D-37).
- The seven native factories in `streamrag/languages/registry.py` and their `except ImportError` branch (D-37).
- The `ping` and `shutdown` actions and `getScriptKind` in the Node server (D-37).
- The daemon's `_PARSER_EXTENSIONS` copy of the extension list: `streamrag/languages/table.py` is the only one
  (D-38).
- The Rust and Java toolchains have no place in CI (D-42).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| native-parsers-A1 | Who owns a parser process? | The project daemon owns one Node parser as its child, held by `NodeParser` in `streamrag/parsers/node.py`; nothing is shared between projects. | D-37 |
| native-parsers-A2 | What happens when a parser dies or hangs? | A parser that dies is started again after waits of 1 s and 5 s (design constants), and the third failure in a row switches it off for the daemon's life. A parser that hangs is killed at the 5 s budget, the file gets `failed/timeout`, and the timeout does not count as a failure. | D-37 |
| native-parsers-A3 | What does a native syntax error mean? | `failed/syntax`, and the file keeps its last good nodes. The Node server reads the parse diagnostics and answers `{ok: false, kind: "syntax"}`. | D-37 |
| native-parsers-A4 | Is the producing tier recorded? | Yes, per file. Each time the parser enters `running`, every file stored as `tree-sitter` with one of the eight extensions goes on the indexer's work queue. | D-37 |
| native-parsers-A5 | What about a partial native answer? | Every tier is allowed to omit and never to invent, and the Rust binary that answered `ok` with includes only is deleted. | D-37 |
| native-parsers-A6 | What is the status of the Rust binary? | It is deleted; Rust, C and C++ use tree-sitter. | D-37 |
| native-parsers-A7 | Does the parse cache stay? | No, it is deleted with `NativeParserBridge`. | D-37 |
| native-parsers-A8 | Does the registry's `ImportError` branch stay? | No, it is deleted with the seven native factories, and msgpack is a base dependency. | D-37 |
| native-parsers-A9 | How is compatibility checked, and what is shipped? | The child's first frame is `hello` with `protocol: 1` and the compiler version, and it carries no build id. The Node bundle stays tracked and rebuilt in CI, and the jar is deleted. | D-37 |
| native-parsers-A10 | Where does the string-literal IPC rule apply? | It is a per-language flag in the language table, on for the `js` family only and only for `invoke('name')`; the names go in `ipc_calls`. | D-38 |

## How to check

From D-37:

- `ls` fails for `parsers/rust`, `parsers/java`, `streamrag/parsers/manager.py`, `streamrag/parsers/bridge.py` and
  `streamrag/parsers/wrapper.py`, and for every regex extractor (`regex_base.py`, `typescript.py`, `javascript.py`,
  `react.py`, `rust.py`, `c.py`, `cpp.py` and `java.py`, all in `streamrag/languages/`).
- `grep -n "parser.jar" tests/test_cli.py` is empty.
- `find "$STATE" -path "*parsers*" \( -name "*.sock" -o -name "*.pid" \)` prints nothing after indexing a TypeScript
  fixture, where `STATE` is the state directory of the test's temporary home.
- Ping shows `parsers.typescript == "not_started"` for a Python-only project and `"running"` after a `.ts` file is
  ingested.
- Killing the Node child three times in a row leaves `parsers.typescript` at `fallback(crashed)`, state `ready`, and
  TypeScript files still indexed with tier `tree-sitter`.
- With `node` removed from PATH the value is `fallback(node_missing)` and `status --json` returns a summary.
- A stub child that never answers one request gives that file `failed/timeout`, a new child process id for the next
  request, and no change in the failure count.
- A stub child whose first frame has `protocol: 2` gives `fallback(protocol_mismatch)`.
- Killing the child once and waiting brings `running` back and parses again every file stored with tier
  `tree-sitter`, with no journal entry for a file whose names did not change.
- Four threads parsing four files through one `NodeParser` each get the reply with their own `id`.
- `const x = ;` in a `.ts` file gives `failed/syntax` on the Node tier and on the tree-sitter tier, and the file's
  earlier nodes stay.
- A C file with one unreadable macro call and two functions gives status `ok` and both functions.
- `function outer(){ doThing(1); }` gives exactly one function on both TypeScript tiers.
- `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`.
- `("word " * 4801)[:24001]` as `a.c` returns inside the 5 s guard.
- `grep -rn "build_registry(" streamrag hooks scripts` shows the definition and one call in `streamrag/daemon/`.
- `grep -n "getScriptKind\|'ping'\|'shutdown'" parsers/typescript/src/*.ts` is empty.
- Daemon exit leaves no child process.
- A second daemon on another project starts its own child.

From D-20:

- Killing the Node child three times leaves `state` at `ready` and `parsers.typescript` at `fallback(...)`.
- `grep -rn "_maybe_auto_init\|parser_off" streamrag` is empty.

From D-29:

- A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s, and a second file extracted while the
  stub still sleeps returns `ok`.
- A stub that raises `ValueError` returns `failed/parser_error`.
- A module changed to a syntax error keeps its nodes, has status `failed` and reason `syntax`, adds a `failed_files`
  notice to `get_callers`, and the next valid save reconciles and clears the entry.
- `x.unknownext` returns `unsupported/extension`.
- A `.py` source of 1,000,001 bytes returns `unsupported/too_large`.

From D-38:

- For each fixture in `tests/conformance/`, every tier of that language returns entities equal to `expected.json` in
  kind, name, `line_start`, `line_end`, `calls`, `inherits`, `imports`, `type_refs`, `params`, `decorators` and
  `tags`.
- On every tier, adding a comment and reformatting whitespace leave every `signature_hash` unchanged, and every hash
  has 16 hexadecimal characters.
- `grep -n "getScriptKind\|substring(0, 12)" parsers/typescript/src/*.ts` is empty.
- `emit("x")` in a Java fixture creates no reference.
- Registry lookups succeed for `a.mts`, `a.cts`, `a.mjs`, `a.cjs` and `A.TS`, and `a.C` returns `unsupported`.
- `grep -rnE "[\"']\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|mts|cts|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|java)[\"']" streamrag
  --include=*.py | grep -v "^streamrag/languages/table.py:"` is empty.

From D-42:

- The CI run on `main` shows a macOS job and no skipped test under `--require-native`.
- `grep -rn "STREAMRAG_REQUIRE_NATIVE" . --include="*.py" --include="*.yml" --include="*.md" --exclude-dir=docs` is
  empty.
- The CI step that rebuilds the TypeScript bundle and compares it with the tracked file is present, and CI sets up no
  Rust or Java toolchain.

From D-41:

- `python benchmarks/accuracy/run.py --check` exits 2 with `PATH` stripped of `node`.
- `grep -n "daemon_client\|ParserDaemonManager\|process_change\|resolve_all_edges" benchmarks/scale.py
  benchmarks/accuracy/run.py` is empty.

From D-05:

- `HOME=$(mktemp -d) bin/streamrag doctor --json` parses as one JSON array whose items each have the keys `name`,
  `ok`, `required`, `detail` and `fix`.
- With no `node` on PATH, `doctor` exits 0 and the Node item has `required == false` and `ok == false`.
