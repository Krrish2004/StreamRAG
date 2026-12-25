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
  <img alt="Target design. TypeScript and JavaScript files go to the daemon, which owns one Node parser as a child process and talks to it over stdin and stdout. tree-sitter, inside the daemon, is the fallback when the child is off. The socket and PID files, the Rust binary and the JVM parser are each marked with a cross: deleted." src="../figures/m-native-parsers-light.webp">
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
   `typescript.sock` (`registry.py:109,124,139`), three on `rust.sock` (`registry.py:154,169,184`) and one on
   `java.sock` (`registry.py:199`).
3. The socket folder is `~/.claude/streamrag/parsers`. It is written twice: `registry.py:100`, evaluated at import,
   and `streamrag/parsers/manager.py:53`. A test holds the two equal (`tests/test_native_wiring.py:288-305`).

**Starting a parser.**

4. `_PARSER_EXTENSIONS` maps each parser to its extensions (`streamrag/daemon.py:121-125`).
5. `_start_parsers_for` starts a parser when one of its extensions is present. It adds the parser's name to
   `_parsers_tried` first and never tries that name again (`streamrag/daemon.py:571-580`). The first index calls it
   in an executor thread (`daemon.py:557`); `_apply_content` and `_process_file_change` call it inline
   (`daemon.py:535,918`).
6. `ensure_running` holds a `threading.Lock`, which protects one process only (`manager.py:43,197`). When the socket
   file exists it pings, with 2 s allowed for the connect and for each read, and reuses the parser on success
   (`manager.py:199-203`; `streamrag/parsers/bridge.py:105-118`). On a failed ping
   it calls `stop`, then `start` (`manager.py:206-208`).
7. `start` removes an existing socket file (`manager.py:79-80`), builds the command from `DAEMON_COMMANDS`
   (`manager.py:26-30,83`), and runs it with stdout and stderr sent to `/dev/null` and in a new session
   (`manager.py:105-112`). It writes a PID file (`manager.py:116-117`) and waits for the socket file to appear,
   checking 100 times at 0.1 s intervals (`manager.py:120-126`). When it does not appear, the process is killed and
   the PID file removed (`manager.py:134-141`).
8. Each server also removes an existing socket file and writes the PID file itself (`parsers/typescript/src/server.ts:57-59,115`;
   `parsers/rust/src/main.rs:309-311,327`; `parsers/java/src/main/java/streamrag/Server.java:38,45`).

**Parsing one file.**

9. The update pipeline calls `ext.extract(source, file_path)` (`streamrag/bridge/_original.py:329`).
10. `NativeExtractor.extract` encodes the text as UTF-8 and runs `bridge.parse` through `_run_async`
    (`streamrag/parsers/wrapper.py:136-137`). `_run_async` submits `asyncio.run` to a shared pool of 4 threads and
    waits 10 s (`wrapper.py:47,52-61`).
11. `bridge.parse` hashes text plus path. When the hash equals the one stored for that path, it returns the cached
    list (`streamrag/parsers/bridge.py:70-75`). Otherwise it sends a `parse` request and stores the answer in a
    cache of 500 paths, least recently used out first (`bridge.py:15,74,79-88`). A reply that is not `ok`, or an exception, returns
    `None` (`bridge.py:89-92`).
12. `_send_request` opens a new connection per request with a 5 s timeout on connect and on each read
    (`bridge.py:21,105-118`). A reply over 64 MB raises (`bridge.py:14,116-117`).
13. The request is `{"action", "source", "file_path"}` in msgpack behind a 4-byte big-endian length
    (`streamrag/parsers/protocol.py:13-17,26-28`). msgpack is imported inside the functions (`protocol.py:15,22`).
14. Each server knows three actions: `ping`, `shutdown`, `parse` (`server.ts:25-49`; `main.rs:157-172`;
    `Server.java:172-190`). The Rust server picks `syn` or libclang from the extension and answers `ok: false` for
    any other extension (`main.rs:187-250`).
15. A non-`None` answer is turned into `ASTEntity` objects, and a regular expression adds string arguments of
    `invoke`, `emit`, `dispatch`, `listen`, `on` and `once` to `calls` (`wrapper.py:23-25,138-141`).
16. On `None` or an exception, `extract` calls the fallback; when the fallback raises too, it returns an empty list
    (`wrapper.py:142-159`). The logging is at debug level only: the bridge logs a failed request (`bridge.py:90-92`)
    and `extract` logs an exception such as the 10 s timeout (`wrapper.py:142-148`). A reply that is not `ok` is
    logged nowhere (`bridge.py:89`). Run in a temporary home, a reply of `{ok: false}` gave the fallback's result and
    no log line.

**Stopping.**

17. On exit the daemon calls `_stop_parsers_if_unused` (`streamrag/daemon.py:803,1892`). When another project's
    daemon socket accepts a connection, nothing is stopped; otherwise `stop_all` runs (`daemon.py:680-689`).
18. `stop` sends `shutdown`, terminates the process it started, or else sends SIGTERM to the process id in the PID
    file, then removes both files (`manager.py:146-187`). `stop_all` does this for every known parser and shuts the
    thread pool (`manager.py:210-228`).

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
- **Wire format**: a 4-byte big-endian length, then msgpack. Request `{"action": str, "source": bytes, "file_path": str}`,
  reply `{"ok": bool, "entities": list, "error": str}` (`streamrag/parsers/protocol.py:3-6,13-28`).
- **Entity dict**: the keys read by `_dict_to_entity` are `entity_type`, `name`, `line_start`, `line_end`,
  `signature_hash`, `structure_hash`, `calls`, `uses`, `inherits`, `imports` (pairs), `type_refs`, `type_context`,
  `params`, `decorators`, `old_name`; a missing key gets a default (`wrapper.py:184-213`).
- **Paths on disk**: `<socket folder>/<language>.sock` and `<language>.pid` (`manager.py:57-63`), with the socket
  folder written a second time in the registry (`streamrag/languages/registry.py:100`).
- **Command lines**: `node parsers/typescript/dist/server.js --socket <path>`, the Rust binary
  `parsers/rust/target/release/streamrag-parser` (built locally, not in the repository) and
  `java -jar parsers/java/target/parser.jar` (`manager.py:26-30`). The Rust binary's path is joined to the plugin
  folder; `node` and `java` are found on PATH and their relative arguments resolve because the process runs with
  the plugin folder as its working directory (`manager.py:87-88,107`).
- **Ping** answers `{ok: true}` and nothing else (`parsers/typescript/src/server.ts:26-27`;
  `parsers/rust/src/main.rs:158-161`; `parsers/java/src/main/java/streamrag/Server.java:173`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| The runtime or binary is missing | `start` logs one warning and returns `False` (`manager.py:142-144`); the name stays in `_parsers_tried` (`daemon.py:576`); every file then fails to connect and uses the fallback (`bridge.py:90-92`, `wrapper.py:150-152`) | A start failure. After 3 failures in a row the parser is off for the daemon's life, ping reports `fallback(reason)`, answers carry a `fallback_parser` notice (D-37) and the daemon state is `degraded` with `parser_off` (D-20) |
| A parser dies while the daemon runs | Never started again (`daemon.py:574-576`); each file fails to connect, the bridge logs at debug (`bridge.py:90-92`) and the fallback runs (`wrapper.py:150-152`) | Restarted after waits of 1 s, 5 s and 30 s (design constants), then switched off as above (D-37) |
| A parser hangs | Each file waits for the bridge's 5 s read timeout (`bridge.py:21,114`), and never longer than the 10 s limit of `_run_async` (`wrapper.py:52-61`), then falls back (`wrapper.py:150-152`). Run in a temporary home against a socket that accepts and never answers, one file took 5.0 s | The registry's guard ends the file after 5 s (design constant) with `failed/timeout`; the file keeps its last good nodes (D-29) |
| Another daemon's ping takes over 2 s | That daemon stops the shared parser, by `shutdown` and by SIGTERM to the PID file's process (`manager.py:201-207,171-180`) | No parser is shared, so no other daemon can stop it (D-37) |
| Two daemons start the same parser together | The second removes the first's socket file (`manager.py:79-80`, `server.ts:57-59`); the first process keeps running in its own session (`manager.py:111`) | Each daemon starts its own child (D-37) |
| A Rust or Java file has a syntax error | The parser answers `ok: false` (`parsers/rust/src/rust_parser.rs:733-743`; `parsers/java/src/main/java/streamrag/Parser.java:116-122` with `Server.java:186-187`), the bridge returns `None` (`bridge.py:89`) and the fallback parses the file (`wrapper.py:152`) | Both parsers are deleted. A healthy native parser that reports a syntax error gives `failed/syntax` and the file keeps its last good nodes (D-37, D-29) |
| libclang is missing | C and C++ answers are `ok: true` with includes and macros only (`parsers/rust/src/c_parser.rs:598-614`, `parsers/rust/src/cpp_parser.rs:914-929`); the fallback is not used (`wrapper.py:138`) | The binary is deleted; C and C++ use tree-sitter (D-37) |
| msgpack is not installed | Every parse raises inside `bridge.parse` (`protocol.py:15`), is swallowed (`bridge.py:90-92`) and falls back | msgpack is a base dependency (D-03, D-37) |
| The fallback raises too | An empty list (`wrapper.py:153-159`), which the caller reads as "no entities" | `failed/parser_error` from the guard, logged at warning with the path (D-29) |
| A parser from an older install is still running | Reused when it answers ping (`manager.py:199-203`) | Start ends with `hello`; a different protocol version or build id is a start failure with the reason logged (D-37) |
| The parser prints an error and exits at start | Output is discarded (`manager.py:109-110`); two warnings are logged (`manager.py:124,129-133`) | Parser stderr goes to a log beside the daemon log (D-37); each parser start is logged (D-21) |
| The source is larger than the limits | The daemon's file reader skips a file over `MAX_FILE_BYTES`, 1,000,000 bytes (`daemon.py:76,526`). The parser client has no size check of its own (`bridge.py:110-112`); the Java server closes the connection above 64 MB with no reply (`Server.java:104-106`) | The guard refuses a source over `MAX_SOURCE_BYTES = 1 MB` (existing value) for every tier, and the daemon's own check is removed (D-29) |
| The daemon exits | Parsers are stopped unless another daemon socket is live (`daemon.py:680-689`) | The child exits when its stdin closes; daemon exit leaves no child process (D-37) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| Parsers are shared by every project on the machine, but only a lock inside one process coordinates them. Two daemons race, and the loser's parser keeps running with no socket | `manager.py:43,53,79-80,111,197`; `server.ts:57-59`; `main.rs:309-311`; `Server.java:38` | High | D-37 |
| One daemon's failed 2 s ping stops a parser other projects are using. The Node server parses on its only thread, so a long parse delays ping | `manager.py:201-207,171-180`; `server.ts:42,77-110` | High | D-37 |
| A parser that dies is never started again, and nothing reports it. `is_running` and `cache_stats` have no caller outside this package | `daemon.py:574-576`; `manager.py:230`; `bridge.py:38` | High | D-37 |
| The switch to the fallback is logged at debug level or not at all (a reply that is not `ok` logs nothing), and nothing records which extractor produced a file's nodes | `bridge.py:89-92`; `wrapper.py:142-152` | High | D-37, D-29 |
| A C or C++ file parsed without libclang counts as a success with includes and macros only | `parsers/rust/src/c_parser.rs:598-614`; `parsers/rust/src/cpp_parser.rs:914-929`; `wrapper.py:138` | High | D-37 |
| A syntax error in Rust or Java sends the file to another extractor while it is being edited, and back when it parses | `parsers/rust/src/rust_parser.rs:733-743`; `parsers/java/src/main/java/streamrag/Parser.java:116-122`; `bridge.py:89`; `wrapper.py:152` | Medium | D-37, D-29 |
| A hung parser costs 5 s per file (measured once, see Failure behaviour) and at most 10 s. `future.cancel()` does not stop a running thread, and the pool has 4 threads | `bridge.py:21,114`; `wrapper.py:47,52-61` | Medium | D-29, D-10 |
| Cached entity lists are changed by the caller: `calls` from the cached dict is passed into `ASTEntity` and appended to | `wrapper.py:178,204-211`; `bridge.py:75` | Medium | D-37 |
| Seven bridges and seven caches serve three sockets. A cache holds up to 500 files with no byte limit, and `clear_cache` has no caller in `streamrag/` | `registry.py:109,124,139,154,169,184,199`; `bridge.py:15,46` | Low | D-37 |
| The `ImportError` branch never runs: msgpack is imported inside functions, so building a native extractor cannot raise it | `registry.py:228-233`; `protocol.py:15,22` | Low | D-37, D-03 |
| `stop` sends SIGTERM to whatever process id the PID file holds. Manager and server both write that file. Rust and Java derive its path with an unanchored replace | `manager.py:116-117,176-178`; `server.ts:61,115`; `main.rs:48,327`; `Server.java:35,45` | Medium | D-37 |
| A failed start cannot be diagnosed: output is discarded, and "ready" means the socket file exists, not that the parser answers | `manager.py:109-110,121,124,129-133` | Medium | D-37, D-21 |
| The protocol has no version. Ping answers `{ok: true}`, so a parser left by an older install is reused | `server.ts:26-27`; `main.rs:158-161`; `Server.java:173`; `manager.py:199-203` | Medium | D-37 |
| The string-literal rule runs on every native language, so `on("x")` or `emit("x")` in Java, C, C++ or Rust adds `x` to `calls` | `wrapper.py:23-25,140` | Medium | D-38 |
| The extension list exists in several places, and the socket folder in two | `daemon.py:121-125`; `registry.py:100,112,127,142,157,172,187,202`; `main.rs:193-224`; `parser.ts:104-110`; `manager.py:53` | Low | D-38, D-37 |
| The client sets no request size limit; the Java server drops an oversized frame with no reply | `bridge.py:110-112`; `Server.java:104-106` | Low | D-29 |
| `doctor` prints "full parser" from PATH lookups and a file check; it never asks a parser to answer | `cli.py:133-139` | Medium | D-05 |
| The Java server starts one thread per connection with no bound | `Server.java:57` | Low | D-37 |
| The Rust binary is not shipped and has no CI step; the jar is shipped and no CI step compares it with its sources; their tests skip when the binary or jar is absent | `parsers/rust/.gitignore:1`; `parsers/java/.gitignore:1-3`; `.github/workflows/correctness.yml:22-26`; `tests/test_c_native.py:25`; `tests/test_java_native.py:26` | Medium | D-37, D-42 |
| No test covers two managers on one socket folder, `_stop_parsers_if_unused`, or what the daemon does after a parser dies | `tests/test_native_wiring.py:288-305` is the only test of the shared folder; `tests/test_parser_manager.py:305` tests one manager restarting after a failed ping; no file under `tests/` names `_stop_parsers_if_unused` (`daemon.py:680-689`) | Medium | D-37, D-42 |

## Target design

Nothing in this section is built.

**What remains.** One native parser: the Node parser for TypeScript, JavaScript, TSX, JSX, MTS and CTS. It uses the
TypeScript compiler; its bundle stays tracked and is rebuilt in CI (D-37, D-42). tree-sitter is the only fallback for
that language family and is used only when the Node parser is unavailable (D-37). Rust, C, C++ and Java are parsed by
tree-sitter extractors and have no native parser (D-37). Extraction runs in the daemon's worker pool (D-10).

**Owner and transport.** The Node parser is a child process of the project daemon. It speaks the existing
length-prefixed msgpack protocol over stdin and stdout. There are no socket files, no PID files and no sharing
between projects; a second daemon on another project starts its own child (D-37). The child exits when its stdin
closes (D-37).

**Start.** The child is started off the event loop, in the worker pool, the first time a matching file is ingested
(D-37, D-10). Start-up ends with a `hello` reply that carries the protocol version and a build id; a mismatch is a
start failure with the reason logged (D-37). Parser stderr goes to a log beside the daemon log (D-37), and each
parser start is logged (D-21).

**Health.** After a failure the daemon restarts the child with waits of 1 s, 5 s and 30 s (design constants). After
3 failures in a row the parser is switched off for the daemon's life and its languages use the fallback (D-37). The
daemon state is then `degraded` with reason `parser_off` (D-20).

**Public surface.**

- Extraction returns `ExtractionResult(status, entities, reason, tier)`; the tier of this parser is `native` (D-29,
  and the term "Tier" in decisions.md).
- A healthy native parser that reports a syntax error gives `failed/syntax`, and the file keeps its last good nodes
  (D-37, D-29).
- Ping reports `parsers: {typescript: running | fallback(reason)}`, shown by `status`, `doctor` and the dashboard
  (D-37). `doctor` checks that Node is present and that the TypeScript parser answers `hello` (D-05).
- Answers that touch fallback-parsed files carry a `fallback_parser` notice (D-37, D-08).
- The daemon owns one registry and injects it into the bridge; no other code builds one (D-37).

**State.** The daemon holds the child process and its health. The tier that produced a file's nodes is stored per
file and saved in the state file as `{hash, tier}` (D-37, D-39). A file whose stored tier is `tree-sitter` while the
Node parser is running is parsed again at start (D-37).

**Limits.** One guard in the registry covers every tier: it runs extraction in the worker pool, refuses a source over
`MAX_SOURCE_BYTES = 1 MB` (existing value), allows 5 s per file (design constant), and catches every exception
(D-29). msgpack is a base dependency (D-03, D-37).

**The string-literal rule.** It is a flag per language in `streamrag/languages/table.py` (a new file), on for TypeScript and
JavaScript only and only for `invoke('name')`. Matching of `on()` and `emit()` is deleted (D-38).

**Deleted.**

- The Rust, C and C++ binary, `parsers/rust` (D-37).
- The JVM parser, `parsers/java`, and its tracked jar (D-37).
- `ParserDaemonManager`, which is all of `streamrag/parsers/manager.py`, with the socket and PID files (D-37).
- The parse cache in `NativeParserBridge` (D-37).
- The `ImportError` branch in `create_default_registry` (D-37).
- The daemon's `_PARSER_EXTENSIONS` copy of the extension list: the new `streamrag/languages/table.py` is the only one (D-38).
- The Rust and Java toolchains have no place in CI (D-42).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| native-parsers-A1 | Who owns a parser process? | The project daemon owns one Node parser as its child; nothing is shared between projects. | D-37 |
| native-parsers-A2 | What happens when a parser dies or hangs? | It is restarted after waits of 1 s, 5 s and 30 s, and after 3 failures in a row it is switched off for the daemon's life and the fallback is used. | D-37 |
| native-parsers-A3 | What does a native syntax error mean? | A healthy native parser that reports a syntax error gives `failed/syntax` and the file keeps its last good nodes. | D-37 |
| native-parsers-A4 | Is the producing tier recorded? | Yes, per file; a file stored as `tree-sitter` while the Node parser is running is parsed again at start. | D-37 |
| native-parsers-A5 | What about a partial native answer? | Every tier is allowed to omit and never to invent, and the Rust binary that answered `ok` with includes only is deleted. | D-37 |
| native-parsers-A6 | What is the status of the Rust binary? | It is deleted; Rust, C and C++ use tree-sitter. | D-37 |
| native-parsers-A7 | Does the parse cache stay? | No, the parse cache in the bridge is deleted. | D-37 |
| native-parsers-A8 | Does the registry's `ImportError` branch stay? | No, it is deleted and msgpack is a base dependency. | D-37 |
| native-parsers-A9 | How is compatibility checked, and what is shipped? | Start-up ends with a `hello` reply carrying the protocol version and a build id, the Node bundle stays tracked and rebuilt in CI, and the jar is deleted. | D-37 |
| native-parsers-A10 | Where does the string-literal IPC rule apply? | It is a per-language flag in the language table, on for TypeScript and JavaScript only and only for `invoke('name')`. | D-38 |

## How to check

From D-37:

- `ls parsers/rust parsers/java` fails, and `ls` fails for every regex extractor (`regex_base.py`, `typescript.py`,
  `javascript.py`, `react.py`, `rust.py`, `c.py`, `cpp.py` and `java.py`, all in `streamrag/languages/`).
- After indexing a TypeScript fixture, no `*.sock` or `*.pid` file exists under the state directory's `parsers` path.
- Killing the Node child three times leaves ping `parsers.typescript` at `fallback(...)` with TypeScript files still
  indexed.
- `function outer(){ doThing(1); }` gives exactly one function on both TypeScript tiers.
- `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`.
- The 24 KB C input returns inside the 5 s guard.
- Daemon exit leaves no child process.
- A second daemon on another project starts its own child.

From D-29:

- A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s.
- A module changed to a syntax error keeps its nodes, has status `failed`, and adds a `failed_files` notice to
  `get_callers`; the next valid save reconciles.
- `x.unknownext` returns `unsupported`.

From D-38:

- The conformance suite asserts, per language fixture, identical entity names, import pairs, tags and scoping across
  tiers, and that adding a comment leaves every `signature_hash` unchanged.
- `emit("x")` in a Java fixture creates no reference.
- Registry lookups succeed for `a.mts`, `a.cts` and `A.TS`.
- A grep for extension literals in `streamrag/**/*.py` matches only `languages/table.py` (the new `streamrag/languages/table.py`).

From D-42:

- The CI run on `main` shows no skipped test under `STREAMRAG_REQUIRE_NATIVE=1`.
- The CI step that rebuilds `parsers/typescript/dist` and runs `git diff --exit-code dist` is present, and CI sets up
  no Rust or Java toolchain.

From D-05:

- `HOME=$(mktemp -d) bin/streamrag doctor --json` parses as one object per check, and one check is the TypeScript
  parser answering `hello`.
